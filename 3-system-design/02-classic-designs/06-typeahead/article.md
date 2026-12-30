# Typeahead

Typeahead has two halves. The client half waits until the user pauses typing, fetches suggestions, shows a dropdown, and throws away responses that arrive out of order. The server half hides a surprisingly deep question. How do you return the **best** completions of a prefix in a few milliseconds, out of tens of millions of queries, when "best" changes every hour with what people actually search?

The answer turns out not to be a database at all. It's a small, precomputed, in-memory structure, rebuilt offline and swapped in atomically. We'll see why from the numbers, then measure the data structures in Java.

## Requirements

**Functional:**

- As the user types, show the top 5 to 10 suggestions for the prefix.
- Rank by popularity, with some personalization (recent searches, language, location).
- Pick up new trends (breaking news) within minutes to hours.
- Submitting a query opens the full search results page, which is a different system ([Full-text search](info:full-text-search)).

**Non-functional:**

- **p99 under 50 ms at the server.** The user is typing; a suggestion that arrives after the next keystroke is useless.
- Highly available, but degradable: if suggestions fail, typing and searching must still work.
- Every keystroke is a request, so the request rate is high.
- No offensive, private or legally problematic suggestions.

**Out of scope:** the search results page and its ranking, spelling correction of submitted queries.

## Estimates

Assume 100 million daily users, 10 searches each per day, and about 5 suggestion requests per search after the client debounces:

| Quantity | Estimate |
|---|---|
| Suggestion requests | 100M × 10 × 5 = 5 billion/day ≈ **58,000/s** average, **~200,000/s** peak |
| Vocabulary | 50 million distinct popular queries × 30 B ≈ **1.5 GB** |
| Top-k lists | a few times the vocabulary, see below: **a few GB** |

The conclusion: the request rate is high, but the data is small. The whole suggestion set **fits in memory on every server**, so each server answers alone, with no network hop to a database. This is a read-heavy, memory-resident, precomputed problem, and 200,000 requests per second becomes "how many identical stateless servers", not "how do we shard a database".

## API

```text
GET /v1/suggest?q=ap&lang=en&limit=8
-> 200 {"q": "ap", "suggestions": ["apple", "app store", "apartments near me", ...]}
   Cache-Control: public, max-age=300
```

The response echoes `q`, so the client can drop answers to a prefix the user has already typed past. Global (unpersonalized) responses are cacheable at the edge; personalized ones aren't, which is why we'll keep personalization as a light layer on top.

## The core decision: the data structure

The query is "given a prefix, return the top 10 completions by popularity". Two parts: find the terms that start with the prefix, then pick the most popular ones among them.

### Finding the prefix range

There are two classic ways to find completions:

- **A sorted array with binary search.** Find the first term `>= prefix`, then read forward while terms still start with the prefix. Contiguous strings, very little overhead.
- **A trie**: a tree with one node per character, where every path from the root spells a prefix.

Both find completions, and both return them **alphabetically**, which isn't what the user wants. Someone typing "ap" wants "apple" and "app store", not "aaa-ap" and "apa". That's the real problem.

### Top-k by popularity

The options:

1. **Scan the prefix range and sort by score** at query time. Simple, but the range for a short prefix is huge.
2. **Precompute the top k at every prefix.** Store, at each trie node, the 10 best completions below it. A lookup walks the prefix and returns the stored list. Memory grows by 10 entries per node, so limit the depth (8 characters is plenty; longer prefixes have few completions anyway) and prune rare nodes.
3. **A search engine** with a completion suggester or edge n-grams (OpenSearch, Elasticsearch): typo tolerance and filters built in, but an operationally heavy cluster.
4. **`LIKE 'ap%'` in a database**: fine for a few thousand terms, not for 200,000 requests per second.

Let's measure options 1 and 2 against plain prefix matching. `Typeahead.java` builds 200,000 synthetic terms with Zipf-like popularity scores, a sorted array, and a trie (a `HashMap` per node) with a precomputed top 10 at every node down to depth 8:

```java
import java.util.*;

public class Typeahead {
    record Term(String text, long score) {}

    // 1. Sorted array: binary search to the first term >= prefix, read forward.
    static List<String> sortedArrayFirst10(String[] sorted, String prefix) {
        int i = Arrays.binarySearch(sorted, prefix);
        if (i < 0) i = -i - 1;
        var out = new ArrayList<String>(10);
        while (i < sorted.length && out.size() < 10 && sorted[i].startsWith(prefix)) {
            out.add(sorted[i++]);
        }
        return out;
    }

    // 2. Trie with precomputed top-10 (by score) at every node.
    static final class Node {
        final Map<Character, Node> children = new HashMap<>();
        List<Term> top = new ArrayList<>();
    }

    static void insert(Node root, Term t, int maxDepth) {
        Node n = root;
        offer(n, t);
        for (int d = 0; d < t.text().length() && d < maxDepth; d++) {
            n = n.children.computeIfAbsent(t.text().charAt(d), c -> new Node());
            offer(n, t);
        }
    }

    static void offer(Node n, Term t) {
        n.top.add(t);
        if (n.top.size() > 10) {
            n.top.sort(Comparator.comparingLong(Term::score).reversed());
            n.top.remove(10);
        }
    }

    static List<String> trieTop10(Node root, String prefix) {
        Node n = root;
        for (int i = 0; i < prefix.length() && n != null; i++) {
            n = n.children.get(prefix.charAt(i));
        }
        if (n == null) return List.of();
        return n.top.stream()
                .sorted(Comparator.comparingLong(Term::score).reversed())
                .map(Term::text).toList();
    }

    // 3. The naive top-k: scan the whole prefix range in the sorted array and sort it.
    static List<String> scanAndSortTop10(Term[] sortedTerms, String[] sorted, String prefix) {
        int i = Arrays.binarySearch(sorted, prefix);
        if (i < 0) i = -i - 1;
        var range = new ArrayList<Term>();
        while (i < sorted.length && sorted[i].startsWith(prefix)) range.add(sortedTerms[i++]);
        range.sort(Comparator.comparingLong(Term::score).reversed());
        return range.stream().limit(10).map(Term::text).toList();
    }

    public static void main(String[] args) {
        var rnd = new Random(42);
        String letters = "abcdefghijklmnopqrstuvwxyz";
        var set = new HashSet<String>();
        while (set.size() < 200_000) {
            int len = 4 + rnd.nextInt(9);
            var sb = new StringBuilder();
            for (int i = 0; i < len; i++) sb.append(letters.charAt((int) Math.min(25, Math.abs(rnd.nextGaussian()) * 8)));
            set.add(sb.toString());
        }
        String[] sorted = set.toArray(String[]::new);
        Arrays.sort(sorted);
        Term[] terms = new Term[sorted.length];
        for (int i = 0; i < sorted.length; i++) {
            // Zipf-like popularity: a few terms are searched far more than the rest.
            terms[i] = new Term(sorted[i], (long) (1_000_000 / Math.pow(1 + rnd.nextInt(sorted.length), 0.9)));
        }

        Node root = new Node();
        for (Term t : terms) insert(root, t, 8);

        String[] prefixes = new String[20_000];
        for (int i = 0; i < prefixes.length; i++) {
            String s = sorted[rnd.nextInt(sorted.length)];
            prefixes[i] = s.substring(0, 1 + rnd.nextInt(Math.min(4, s.length())));
        }

        // Correctness: the trie's precomputed top-10 equals the scan-and-sort answer.
        for (String p : prefixes) {
            var a = trieTop10(root, p);
            var b = scanAndSortTop10(terms, sorted, p);
            if (!new HashSet<>(a).equals(new HashSet<>(b))) throw new AssertionError(p);
        }

        for (int round = 0; round < 3; round++) {   // the last round is the warmed-up one
            long t0 = System.nanoTime();
            int sink = 0;
            for (String p : prefixes) sink += sortedArrayFirst10(sorted, p).size();
            long t1 = System.nanoTime();
            for (String p : prefixes) sink += trieTop10(root, p).size();
            long t2 = System.nanoTime();
            for (String p : prefixes) sink += scanAndSortTop10(terms, sorted, p).size();
            long t3 = System.nanoTime();
            if (round == 2) {
                System.out.printf("sorted array, first 10 alphabetically : %6.1f us/query%n", (t1 - t0) / 1e3 / prefixes.length);
                System.out.printf("trie, precomputed top 10 by score     : %6.1f us/query%n", (t2 - t1) / 1e3 / prefixes.length);
                System.out.printf("scan prefix range and sort by score   : %6.1f us/query%n", (t3 - t2) / 1e3 / prefixes.length);
                System.out.println("(checksum " + sink + ")");
                for (String p : List.of("a", "ab", "abc")) {
                    int lo = -Arrays.binarySearch(sorted, p) - 1;
                    int hi = -Arrays.binarySearch(sorted, p + Character.MAX_VALUE) - 1;
                    System.out.printf("terms starting with \"%s\": %,d%n", p, hi - lo);
                }
            }
        }
    }
}
```

A typical run on an Apple M5 laptop with JDK 25:

```
sorted array, first 10 alphabetically :    0.2 us/query
trie, precomputed top 10 by score     :    0.3 us/query
scan prefix range and sort by score   :  381.6 us/query
(checksum 518853)
terms starting with "a": 19,747
terms starting with "ab": 1,914
terms starting with "abc": 203
```

What the numbers say:

- **Finding the range is cheap either way.** The sorted array and the trie lookup both take a fraction of a microsecond. A pointer-heavy trie isn't automatically faster than binary search over a sorted array; earlier measurements in Python on a different machine even found the sorted array 6 times faster and 8 times smaller than a dict-of-dicts trie. Measure your own implementation.
- **Ranking at query time is the expensive part**, and it's expensive exactly where traffic is highest. A one-letter prefix covers 20,000 terms here and millions in a real vocabulary, and short prefixes are the most common requests. Scan-and-sort is over 1,000 times slower than a precomputed list.
- **Precomputing moves the work offline.** The trie pays the sorting cost once, at build time, and every query becomes a walk of a few nodes.

The checksum line only keeps the JIT from optimizing the loops away. The correctness check before the timings confirms that the precomputed lists match the slow, obviously correct answer.

```smart header="Compact tries"
Production systems rarely use a `HashMap` per node. Lucene's completion suggester uses a finite-state transducer (FST), which shares both prefixes and suffixes and stores weights on the arcs, and double-array tries pack the whole tree into two integer arrays. Same idea, a fraction of the memory.
```

**The choice:** a prefix structure with **precomputed top-k lists per prefix** (depth-limited), built offline from query logs and loaded whole into each server's memory.

## Data model

The serving structure is an immutable file, not a table:

```text
snapshot v2026-12-30T06:00Z
  prefix -> [(query, score), ... up to 10]      for every prefix up to 8 characters
  metadata: build time, source log range, term count, checksum
```

The offline side keeps the inputs:

```sql
-- hourly counts, aggregated from search logs
CREATE TABLE query_counts (
    hour         timestamptz NOT NULL,
    lang         text NOT NULL,
    query        text NOT NULL,
    searches     bigint NOT NULL,
    unique_users bigint NOT NULL,
    PRIMARY KEY (hour, lang, query)
);
```

The score is a time-decayed count: each hour's searches weighted by `0.5^(age / half_life)`, so a query that was hot a month ago fades. The `unique_users` column matters for safety: a query enters the suggestion set only if enough *different* users searched it.

## Architecture

![Typeahead architecture](typeahead-architecture.svg)

**Online, every keystroke (green):**

1. The **client** debounces (100 to 150 ms), cancels stale requests, ignores out-of-order responses and caches per prefix. Each of these cuts server load.
2. The **edge cache** serves the most common short prefixes. One- and two-character prefixes are a large share of traffic and identical for everyone, so a 5-minute TTL at the CDN absorbs much of the 200,000 requests per second ([Caching as a performance tool](info:caching-performance)).
3. The **suggestion service** is stateless apart from its in-memory snapshot. Each instance answers alone; add instances for throughput. If the structure ever outgrows one machine, shard by prefix range, but at a few GB it's simpler to replicate the whole thing.
4. A small **trending index**, rebuilt every few minutes from the stream of recent searches, is merged in at query time, so breaking news appears without waiting for the next full build.

**Offline, every few hours:** search events flow into the query logs, a batch job aggregates them (or a streaming job; to go further, see [Stream processing](info:stream-processing)), applies filters and decay, and the **index builder** writes a new snapshot to object storage. Each server downloads it, validates it, and swaps it in atomically: it loads the new structure next to the old one, then flips one reference. A request sees either the old snapshot or the new one, never a half-built mix. It's a blue-green deployment for data ([Deployment strategies](info:deployment-strategies)).

## Deep dives

**Personalization.** Global popularity is the base. Blend in the user's own recent searches (stored client-side or in a small per-user list), language and region. Keep it cheap: take the precomputed candidates for the prefix, plus the user's recent matches, and re-score a few dozen items. Personalized responses can't be edge cached, so personalize only after the first two or three characters, or only re-rank on the client.

**Typos.** Users mistype. Options from cheap to costly: tolerate one edit only for prefixes of 4 or more characters; an n-gram index; Levenshtein automata (Lucene's fuzzy queries). Each edit distance multiplies the candidates, so keep the distance small and the budget explicit.

**Languages and Unicode.** Normalize case and Unicode forms (NFC), fold diacritics where users expect it ("cafe" finds "café"), and use per-language snapshots. Languages without spaces between words need a tokenizer, not just prefixes.

**Safety and privacy.** Suggestions are shown to strangers, which makes them a publishing surface. Filter offensive and legally problematic terms with a blocklist and human review of the top terms. Never suggest something only one person typed: a query must reach a minimum number of unique users before it can appear, so nobody's private search ("divorce lawyer for jane smith") leaks into the dropdown.

**Manipulation.** Coordinated searching can push a term into suggestions. Count unique users, not searches, rate limit per client, and watch for sudden jumps in the trending index.

**Freshness vs. stability.** A full rebuild every few hours plus a trending index every few minutes is a common split. Rebuilding everything every minute is expensive and makes suggestions flicker.

## Failure modes

| Failure | Effect | Mitigation |
|---|---|---|
| Index build produces garbage (empty, truncated, poisoned) | Bad or no suggestions everywhere | Validate before publishing: term count within 10% of the last build, a fixed list of sample prefixes returns sensible results; keep the previous snapshot and roll back by version |
| Suggestion service down or slow | Empty dropdown | Client timeout of about 100 ms and no retries; typing and search keep working |
| Hot prefix storm (a news event) | Load spike on one prefix | Edge cache and a per-instance cache of hot prefixes |
| Snapshot download fails on some servers | Servers on different versions | Harmless for a while; alert on version skew older than one build |
| Trending index poisoned | An unwanted suggestion appears | Unique-user thresholds, a kill switch for single terms, human review |

## Trade-offs

- **Precomputed top-k vs. compute on demand:** memory and build time vs. query latency.
- **Freshness vs. stability and cost:** frequent rebuilds vs. flickering suggestions and build load.
- **Personalization vs. cacheability:** relevance vs. the edge absorbing most traffic.
- **Typo tolerance vs. latency:** each edit distance multiplies the work.
- **Own structure vs. a search engine:** a simple, fast custom service vs. features you'd otherwise build yourself.

## In the interview

**The first five minutes.** Clarify: how many users, how many suggestions, personalized or not, how fresh. Estimate: about 58,000 requests per second on average, 200,000 at peak, and a 1.5 GB vocabulary. Say the conclusion: "it fits in memory on every server, so this is a precomputed in-memory structure, built offline from query logs; the database isn't on the request path."

**A 45-minute plan.** In minutes: requirements and the numbers that show it fits in memory (0 to 6); API (6 to 8); the data structure and top-k per prefix, the core decision (8 to 18); the offline build and online serving drawing (18 to 26); deep dives on freshness, personalization and filtering (26 to 38); failure modes and trade-offs (38 to 43); questions (43 to 45).

**Three deep dives to expect:**

1. The data structure: how do you get the *most popular* completions, not just any? (Precomputed top-k per prefix, depth limits.)
2. How do suggestions get updated? (Offline aggregation with decay, immutable snapshots, atomic swap, a trending index.)
3. How do you handle 200,000 requests per second? (Client debouncing, edge caching of short prefixes, stateless replicas.)

**Trade-offs to name:** freshness vs. cost, personalization vs. caching, memory vs. latency.

**Common mistakes:**

- Putting `LIKE 'prefix%'` on a database on the hot path.
- Describing a trie that returns alphabetical matches and stopping there.
- Updating the serving structure in place on every search, instead of building offline.
- Forgetting privacy: suggesting rare queries that identify a person.

## Summary

- Typeahead is high in request rate but small in data: the suggestion set fits in memory on every server.
- Finding completions of a prefix is cheap; ranking them by popularity at query time isn't, especially for short prefixes. Precompute the top k at each prefix.
- Build the structure offline from aggregated, decayed, filtered query logs, publish an immutable snapshot, and swap it in atomically; add a small trending index for freshness.
- The client and the edge do much of the scaling work: debounce, cancel, cache short prefixes.
- Suggestions are publishing: filter offensive terms and never surface queries from too few users.
