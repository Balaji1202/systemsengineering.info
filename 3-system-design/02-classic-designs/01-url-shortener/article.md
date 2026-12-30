# A URL shortener

A short link is a tiny API: one write ("shorten this URL") and one read ("where does this code go?"). That makes it the perfect first design. Every hard idea of the later designs, from ID generation and caching to replication and abuse, shows up here in miniature, and the numbers are small enough to reason about in your head.

And the mechanism is simple: a redirect is just an HTTP response with a status code and a `Location` header, which the browser follows.

We'll follow the method from [The design conversation](info:design-conversation): requirements, estimates, API, the core decision, data model, architecture, then the deep dives, failures and trade-offs.

## Requirements

**Functional:**

- Create a short link for a long URL, optionally with a custom alias and an expiry date.
- Redirect a short code to its long URL.
- Count clicks per link.
- Disable or delete a link.

**Non-functional:**

- Redirects are **fast and highly available**: p99 under 50 ms at the server, 99.99% availability. Creating links can be slower.
- Codes never collide: two long URLs never share a code by accident.
- Codes aren't guessable, so nobody can walk through everyone's links.
- Abuse is contained: shortened malware and phishing links can be found and disabled quickly.

**Out of scope:** user accounts and rich analytics dashboards. Say so out loud, so the listener knows you saw them.

## Estimates

We did this one in [Estimation](info:estimation#a-worked-example-a-url-shortener). Assume 100 million new links per month, 100 reads per write, about 500 bytes per record, kept for five years:

| Quantity | Estimate |
|---|---|
| Writes | 100M / 2.6M s ≈ **40/s** average, ~200/s peak |
| Reads | **4,000/s** average, **~20,000/s** peak |
| Storage | 6 billion links × 500 B ≈ **3 TB**, ~9 TB with 3 replicas |
| Cache | 20 million hot links × 100 B ≈ **2 GB** |

The conclusion: throughput is easy. One cache node and a few database replicas cover the reads, and 200 writes per second is nothing for a database. The real concerns are the **key space** (6 billion codes), **availability** of the redirect path and **durability** of 3 TB.

## API

```text
POST   /v1/links           {"url": "https://...", "alias": "spring-sale", "expires_at": "2027-06-01T00:00:00Z"}
       -> 201 {"code": "aZ3k9Qp", "short_url": "https://sho.rt/aZ3k9Qp"}
GET    /{code}             -> 302, Location: <long url>     (404 if unknown, 410 if disabled)
DELETE /v1/links/{code}    -> 204
```

Creation should be idempotent: a client that times out and retries must not get two codes. Accept an `Idempotency-Key` header and store it with the link, as described in [Reliability patterns](info:reliability-patterns).

**301 or 302?** A `301 Moved Permanently` may be cached by browsers and CDNs forever. That saves traffic, but you stop seeing clicks, and deleting a malicious link doesn't take effect for people who already cached it. A `302 Found` sends every click through you, which keeps analytics and control. Most shorteners use `302` (or a `301` with a short `Cache-Control: max-age`) and record clicks asynchronously.

## The core decision: generating the code

The code must be **short**, **unique** and **not sequential**. There are three families of answers.

### Random codes with a collision check

Pick 7 random characters from the 62 letters and digits (`0-9A-Za-z`), insert with a unique constraint, retry on conflict. How often do random codes collide? It's the birthday problem: the chance that at least two of `n` random codes in a space of size `N` are equal is about `1 - e^(-n²/2N)`. Here is the table, computed by `Birthday.java`:

```java
public class Birthday {
    static double collision(double n, double space) {
        return -Math.expm1(-n * (n - 1) / (2 * space));
    }

    public static void main(String[] args) {
        long[] counts = {1_000_000L, 10_000_000L, 100_000_000L, 1_000_000_000L};
        System.out.println("len      space        1M       10M      100M        1B");
        for (int len = 6; len <= 9; len++) {
            double space = Math.pow(62, len);
            StringBuilder row = new StringBuilder(String.format("%3d  %9.2e", len, space));
            for (long n : counts) {
                row.append(String.format("  %8.4f%%", 100 * collision(n, space)));
            }
            System.out.println(row);
        }
        double space7 = Math.pow(62, 7);
        System.out.printf("first collision expected after about %.1f million codes (7 chars)%n",
                Math.sqrt(Math.PI * space7 / 2) / 1e6);
    }
}
```

```
len      space        1M       10M      100M        1B
  6   5.68e+10   99.9850%  100.0000%  100.0000%  100.0000%
  7   3.52e+12   13.2362%   99.9999%  100.0000%  100.0000%
  8   2.18e+14    0.2287%   20.4672%  100.0000%  100.0000%
  9   1.35e+16    0.0037%    0.3687%   30.8820%  100.0000%
first collision expected after about 2.4 million codes (7 chars)
```

With 7 characters, the first collision is expected after only about 2.4 million links, and we plan to store 6 billion. That sounds alarming, but it isn't a problem **if you check**. Each new insert collides only if it hits one of the codes already taken: with 6 billion codes in a space of 3.5 × 10¹², that's 0.17% of inserts, each costing one retry. The unique constraint turns a collision into a retry.

```warn header="Collisions are fine; unchecked collisions aren't"
The bug isn't "random codes can collide". It's code that generates a random code and writes it with an upsert or a plain `put` into a key-value store, silently overwriting someone else's link. Always insert with a uniqueness check (`INSERT ... ON CONFLICT DO NOTHING` and look at the row count, or a conditional put).
```

### A counter, encoded in base 62

Take a unique number from a counter and write it in base 62: ID 125 becomes `21`, and 3.5 trillion IDs fit in 7 characters. No collisions, no retries. But sequential codes are **enumerable**: if your link is `0000aZ3`, then `0000aZ4` is someone else's. Anyone can scrape every link, and your growth rate is public.

The fix keeps the counter and hides the order. A **keyed permutation** maps each number to another number in the same range, one to one, so codes look random but can't collide. A small Feistel network does it: split the number into two halves and run a few rounds of "mix one half with a keyed hash of the other". Every round can be undone, so the whole function is a bijection.

```java
public class ShortCodes {
    static final String ALPHABET =
            "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
    static final int HALF_BITS = 20;                 // 40-bit ids: about 1.1 trillion codes
    static final long HALF_MASK = (1L << HALF_BITS) - 1;

    private final long[] roundKeys = new long[4];

    ShortCodes(long secret) {
        for (int i = 0; i < roundKeys.length; i++) {
            roundKeys[i] = mix(secret + i);
        }
    }

    // A keyed, reversible shuffle of 0 .. 2^40-1 (a 4-round Feistel network).
    long scramble(long id) {
        long left = id >>> HALF_BITS, right = id & HALF_MASK;
        for (long key : roundKeys) {
            long next = left ^ (mix(right ^ key) & HALF_MASK);
            left = right;
            right = next;
        }
        return (left << HALF_BITS) | right;
    }

    long unscramble(long code) {
        long left = code >>> HALF_BITS, right = code & HALF_MASK;
        for (int i = roundKeys.length - 1; i >= 0; i--) {
            long prev = right ^ (mix(left ^ roundKeys[i]) & HALF_MASK);
            right = left;
            left = prev;
        }
        return (left << HALF_BITS) | right;
    }

    static String base62(long value, int width) {
        char[] out = new char[width];
        for (int i = width - 1; i >= 0; i--) {
            out[i] = ALPHABET.charAt((int) (value % 62));
            value /= 62;
        }
        return new String(out);
    }

    static long mix(long z) {                        // SplitMix64 finalizer
        z = (z ^ (z >>> 30)) * 0xbf58476d1ce4e5b9L;
        z = (z ^ (z >>> 27)) * 0x94d049bb133111ebL;
        return z ^ (z >>> 31);
    }

    public static void main(String[] args) {
        String secret = System.getenv("CODE_SECRET");
        if (secret == null) throw new IllegalStateException("set CODE_SECRET");
        var codes = new ShortCodes(Long.parseLong(secret));

        for (long id = 1; id <= 5; id++) {
            long scrambled = codes.scramble(id);
            System.out.printf("id %d -> %s (plain: %s)%n",
                    id, base62(scrambled, 7), base62(id, 7));
        }

        var seen = new java.util.HashSet<Long>();
        for (long id = 0; id < 1_000_000; id++) {
            long s = codes.scramble(id);
            if (!seen.add(s) || codes.unscramble(s) != id) throw new AssertionError(id);
        }
        System.out.println("1,000,000 ids: all codes distinct, all reversible");
    }
}
```

```bash
CODE_SECRET=8263917 java ShortCodes.java
```

```
id 1 -> 0mbKVqX (plain: 0000001)
id 2 -> DD1Ma2G (plain: 0000002)
id 3 -> CagCn7z (plain: 0000003)
id 4 -> B5eQidd (plain: 0000004)
id 5 -> EXMu55k (plain: 0000005)
1,000,000 ids: all codes distinct, all reversible
```

Consecutive IDs give unrelated-looking codes, and the check confirms the mapping is one to one. A 40-bit range holds 1.1 trillion links, far more than our 6 billion, and `62^7 > 2^40`, so every code fits in 7 characters. The secret comes from the environment: whoever knows it can reverse the shuffle, so treat it like any other key ([Secrets management](info:secrets-management)).

```smart header="This hides order, it isn't encryption"
A 4-round Feistel network with a hash as its round function is enough to make codes look random to a casual scraper. It isn't a vetted cipher. If codes must be unguessable against a determined attacker (private document links, for example), use longer random codes from `SecureRandom` instead, and keep the unique constraint.
```

The counter itself must be unique across all API servers. A database sequence works at 200 writes per second; to avoid a call per link, each server reserves a block of 1,000 IDs at a time. [IDs, counters and leaderboards](info:ids-counters-leaderboards) compares this with Snowflake-style IDs.

### Hash the URL

Take the first 7 characters of a hash of the long URL. The same URL always gets the same code, so you deduplicate for free. But truncated hashes still collide (the same birthday table applies), so you need the check-and-retry anyway, and two users who shorten the same URL now share one code, which breaks per-user analytics and deletion.

### The choice

A sensible default: **a counter from reserved ID blocks, scrambled with a keyed permutation, encoded as 7 base-62 characters, with a unique constraint as a safety net.** Custom aliases go through the same unique constraint, and they're the ones that collide in practice ("sale" is taken).

## Data model

```sql
CREATE TABLE links (
    code            text PRIMARY KEY,
    long_url        text NOT NULL,
    created_by      bigint,
    created_at      timestamptz NOT NULL DEFAULT now(),
    expires_at      timestamptz,
    disabled        boolean NOT NULL DEFAULT false,
    idempotency_key text UNIQUE
);
```

There is exactly one access pattern on the hot path: **look up one row by code**. That's a key-value lookup, which any store does well: Postgres with a primary key, DynamoDB, Cassandra. At 3 TB we'll eventually split the table across machines: **partition by a hash of the code** so reads and writes spread evenly ([Partitioning](info:partitioning)). Since codes already look random, even range partitioning would balance well.

Reads outnumber writes 100 to 1, so add **read replicas** ([Replication](info:replication)). Replica lag means a link created a second ago might not be on the replica yet. Handle it the way [Read consistency](info:read-consistency) shows: on a miss, read the primary before returning 404.

## Architecture

![URL shortener architecture](url-shortener-architecture.svg)

The read path (green) is the one that matters:

1. The **CDN or edge** caches redirects for hot codes for a short time (say 60 seconds). A viral link never reaches your servers.
2. The **redirect service** is stateless and scales horizontally. 20,000 requests per second at peak is a handful of instances.
3. **Redis** holds hot codes. With the 80/20 rule, 2 GB of cache absorbs almost all the reads that pass the edge ([Caching patterns](info:caching-patterns)).
4. On a miss, the **link store** answers from a replica, and the service fills the cache.

The write path goes through the API service, which takes the next ID from its reserved block, scrambles and encodes it, and inserts the row.

**Clicks are recorded asynchronously.** The redirect service publishes a click event to a queue ([Message queues](info:message-queues)) and returns the `302` without waiting. An analytics consumer aggregates counts. If analytics falls behind or breaks, redirects are unaffected.

## Deep dives

**Hot keys.** A link shared by a celebrity can get thousands of hits per second for one code. Every layer absorbs it before the store: the CDN, then a small in-process cache in each redirect instance (a few thousand entries with a few seconds of TTL), then Redis. The store only ever sees the first request.

**Negative caching.** Scrapers try codes that don't exist. Cache "not found" for a short time too, or every guess becomes a database read.

**Abuse.** Rate limit link creation per client ([Rate limiting](info:rate-limiting)). Check destinations against malware and phishing blocklists, asynchronously after creation and again periodically. Disabling a link must work fast: set `disabled`, then purge the code from the CDN and Redis, or rely on short TTLs.

**Expiry.** Store `expires_at`, check it on every redirect, and delete expired rows with a background job in batches. Don't count on caches to forget: a cached redirect must also carry a TTL no longer than the link's remaining life.

**URL validation.** Accept only `http` and `https`, reject `javascript:` and `data:` URLs, normalize before storing, and never fetch the destination server-side (to preview it, say) without the SSRF protections from [Injection and SSRF](info:injection-ssrf).

**Multiple regions.** Redirects should be served from the nearest region from replicated data. Creation can go to one home region. Custom aliases need one authoritative owner, so two regions can't both give away "spring-sale" at the same moment.

## Failure modes

| Failure | Effect | Mitigation |
|---|---|---|
| Redis down | All reads hit the store | Edge and in-process caches absorb hot codes; coalesce concurrent misses for the same code ([Surviving a Redis outage](info:redis-outage)) |
| Store primary down | Can't create links | Redirects continue from replicas and caches; creation fails over or returns `503` |
| ID allocator down | Can't reserve new blocks | Each server still has its current block; reserve the next one early |
| Analytics queue down | Click events lost or buffered | Buffer locally with a bound and drop beyond it; redirects never wait |
| A region fails | Users routed elsewhere | Redirect data is replicated to every region |

## Trade-offs

- **Random codes vs. a scrambled counter:** retries on collision vs. a central counter to run.
- **301 vs. 302:** fewer requests vs. analytics and fast takedowns.
- **Replica reads vs. primary reads:** cheaper reads vs. a brief "link not found yet" window.
- **Hash-of-URL deduplication vs. one code per request:** less storage vs. per-user ownership.

## In the interview

**The first five minutes.** Clarify: custom aliases? expiry? analytics? how many links per month? Then state the numbers: about 40 writes and 4,000 reads per second on average, 3 TB over five years. Say the conclusion: "reads are 100 times writes, but both are small; the interesting parts are code generation, caching the redirect path, and abuse."

**A 45-minute plan.** In minutes: requirements and the numbers (0 to 5); the API and the 301-or-302 choice (5 to 10); code generation, the core decision (10 to 18); data model and the architecture drawing with the read path traced (18 to 25); deep dives on hot links, takedown and abuse (25 to 38); failure modes and trade-offs (38 to 43); questions and what you'd do next (43 to 45). Keep an eye on the clock: running out of time before the deep dives is the most common way to lose a strong design.

**Three deep dives to expect:**

1. How do you generate codes? (Birthday math, the check-and-retry, scrambled counters.)
2. A link goes viral: what happens? (Edge, in-process cache, Redis; the store never sees it.)
3. How do you take down a malicious link that's cached everywhere? (302 vs. 301, purge, short TTLs.)

**Trade-offs to name:** 301 vs. 302, random vs. counter, replica lag on fresh links.

**Common mistakes:**

- Using an MD5 or SHA prefix and never mentioning collisions.
- Sequential codes without noticing they're enumerable.
- Recording clicks synchronously on the redirect path.
- Spending ten minutes on sharding a 3 TB dataset that a few machines hold comfortably.

## Summary

- Reads dominate 100 to 1, but both rates are small; the design is about the key space, a fast cached read path, and abuse.
- Random codes collide by the birthday effect (expect the first at about 2.4 million in 7 characters); a unique constraint turns that into a cheap retry.
- A counter scrambled with a keyed permutation gives collision-free codes that don't reveal order.
- Serve redirects from the edge and caches, read replicas behind them, and record clicks asynchronously.
- `302` keeps analytics and fast takedowns; `301` saves traffic but gives up control.
