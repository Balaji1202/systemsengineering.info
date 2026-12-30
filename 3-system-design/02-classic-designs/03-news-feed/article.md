# A social news feed

A feed is an infinite list of posts, newest or most relevant first, with a spinner at the bottom. Behind it sits one of the classic backend trade-offs: **do the work when someone posts, or when someone reads?**

The answer depends on a number most people guess wrong: how unevenly followers are spread across accounts. So before choosing, we'll simulate a follower graph and count.

## Requirements

**Functional:**

- Users follow other users and publish posts.
- A home feed shows recent posts from followed accounts, newest first (ranking comes later, as a deep dive).
- Infinite scroll with stable pagination.

**Non-functional:**

- The feed loads in under **300 ms at p95**.
- A new post reaches followers' feeds within **seconds**: eventual consistency is fine.
- The author sees their own post **immediately**.
- Accounts with millions of followers must not break anything.
- Reads far outnumber writes.

**Out of scope:** likes, comments and media processing; mention them and move on.

## Estimates

Assume 1 million accounts, each posting twice a day. The number that matters isn't the average follower count; it's the **shape** of the distribution. Real social graphs are heavy-tailed: most accounts have a few dozen followers, a handful have millions. We can model that with a Pareto distribution and count what each design would cost:

```java
import java.util.Arrays;
import java.util.SplittableRandom;

public class FanoutSim {
    public static void main(String[] args) {
        int accounts = 1_000_000;
        double alpha = 1.15, minFollowers = 7.5;     // Pareto shape and scale
        var random = new SplittableRandom(42);

        long[] followers = new long[accounts];
        for (int i = 0; i < accounts; i++) {
            double u = 1 - random.nextDouble();      // in (0, 1]
            double f = minFollowers / Math.pow(u, 1 / alpha);
            followers[i] = Math.min((long) f, accounts - 1);
        }
        Arrays.sort(followers);                      // ascending

        long edges = Arrays.stream(followers).sum();
        System.out.printf("follow edges: %,d | median %d | p99 %d | largest %,d%n",
                edges, followers[accounts / 2], followers[accounts * 99 / 100],
                followers[accounts - 1]);
        System.out.printf("top 0.1%% hold %.0f%% of edges, top 1%% hold %.0f%%%n",
                100.0 * topSum(followers, accounts / 1000) / edges,
                100.0 * topSum(followers, accounts / 100) / edges);

        int postsPerDay = 2;
        System.out.printf("push to everyone: %,d inserts/day, worst post %,d inserts%n",
                edges * postsPerDay, followers[accounts - 1]);
        for (long threshold : new long[] {1_000, 10_000, 100_000}) {
            long pushed = 0, pulled = 0;
            for (long f : followers) {
                if (f < threshold) pushed += f; else pulled++;
            }
            System.out.printf("hybrid, pull at >= %,d followers: %,d inserts/day (%.0f%%), "
                    + "%,d accounts pulled, worst post %,d inserts%n",
                    threshold, pushed * postsPerDay, 100.0 * pushed / edges, pulled, threshold - 1);
        }
    }

    static long topSum(long[] sorted, int n) {
        long sum = 0;
        for (int i = sorted.length - n; i < sorted.length; i++) sum += sorted[i];
        return sum;
    }
}
```

```
follow edges: 50,655,696 | median 13 | p99 412 | largest 999,999
top 0.1% hold 33% of edges, top 1% hold 50%
push to everyone: 101,311,392 inserts/day, worst post 999,999 inserts
hybrid, pull at >= 1,000 followers: 58,806,218 inserts/day (58%), 3,628 accounts pulled, worst post 999 inserts
hybrid, pull at >= 10,000 followers: 75,202,464 inserts/day (74%), 276 accounts pulled, worst post 9,999 inserts
hybrid, pull at >= 100,000 followers: 87,524,606 inserts/day (86%), 25 accounts pulled, worst post 99,999 inserts
```

The run is seeded, so you'll get the same numbers. (The largest account is capped at "everyone follows it", 999,999.) The median account has 13 followers, the p99 account 412, and the top 1% of accounts hold half of all follow edges. Real networks are even more skewed. **That shape, not the average, drives the design.**

## API

```text
POST /v1/posts                      {"text": "...", "media": ["m_123"]}   -> 201 {"post_id": "7301...", ...}
GET  /v1/feed?limit=20              -> 200 {"items": [...], "next_cursor": "7299..."}
GET  /v1/feed?limit=20&cursor=7299...
POST /v1/follows                    {"followee_id": 42}
```

Pagination uses a **cursor**, the last post id the client saw, not an offset. With offsets, a new post arriving at the top shifts every page by one, so the user sees a duplicate or misses a post when they scroll. With a cursor, "posts older than 7299..." means the same thing no matter what arrives. Post ids are time-sortable (Snowflake-style, see [IDs, counters and leaderboards](info:ids-counters-leaderboards)), so "older than this id" is also "older than this time".

## The core decision: fan-out on write or on read

**Fan-out on write ("push").** When a user posts, insert the post id into the feed list of each follower. Reading a feed is one cheap lookup of a precomputed list. From the simulation: 101 million inserts a day is about **1,200 writes per second** on average, easy. But one post by the largest account means **a million inserts** at once: a write storm that delays that post (and everyone else's, queued behind it) for minutes. And you do the work for followers who may never open the app.

**Fan-out on read ("pull").** Store posts by author. At read time, fetch recent posts from every account the reader follows and merge them. Writes are trivial, one per post. Reads are expensive and unbounded: a reader following 50 accounts needs 50 lookups and a merge; one following 5,000 needs 5,000. That doesn't fit in 300 ms.

**Hybrid (what large systems do).** Push for ordinary accounts, **pull for the few accounts above a follower threshold**, and merge the two at read time.

Look closely at the simulation, though. With a threshold of 10,000 followers, the hybrid still does 74% of the full fan-out's inserts. It barely reduces the **average** load, because most follow edges belong to many small accounts. What it does is **bound the worst case**: no single post triggers more than 10,000 inserts, and each reader merges at most a few pulled timelines, since only 276 accounts are above the threshold and any one reader follows only some of them.

So the threshold is a choice between two costs: the largest write storm you're willing to absorb, and the number of timelines a reader merges. Say that in the interview, with numbers; it's the core insight of this design.

## Data model

```text
posts      (post_id PK, author_id, text, media_refs, created_at)      -- partitioned by author_id
follows    (follower_id, followee_id)  + reverse index (followee_id, follower_id)
feed:{user_id}  -> Redis sorted set: member = post_id, score = post_id (time-sortable, fits in 53 bits), capped at 800
```

- The **posts** store is the source of truth. Partition it by author, so "recent posts by author X", the pull query, is one partition.
- The **social graph** is stored in both directions: "who do I follow" (for pull) and "who follows me" (for push). Both are partitioned by their first column.
- **Feed lists hold ids, not content.** A post's text appears in thousands of feeds; storing it once and **hydrating** from a post cache at read time keeps feeds small and makes edits and deletions take effect everywhere.
- Feeds are **capped** at the newest 800 ids. Nobody scrolls further; older items come from a slower pull if they do.

```warn header="Sorted-set scores are doubles"
A Redis sorted-set score is a 64-bit floating-point number, exact only for integers up to 2^53. A full 64-bit Snowflake id loses its low bits when used as a score, and two posts in the same millisecond can get the same score or the wrong order. Either use ids that fit in 53 bits, or use the creation time in milliseconds as the score and let Redis break ties by member.
```

## Architecture

![News feed architecture](news-feed-architecture.svg)

**The write path:** the post service stores the post, then publishes a "post created" event. Use the [transactional outbox](info:outbox) so the post and the event can't diverge. **Fan-out workers** consume the events ([Consumer groups](info:consumer-groups)), page through the author's followers, and push the post id into each follower's feed list, skipping authors above the threshold.

Fan-out inserts must be **idempotent**: a worker that crashes halfway is retried, and adding the same post id to a sorted set twice is a no-op. That's [at-least-once delivery](info:delivery-semantics) made safe. Fan-out backlog shows up as consumer lag, which is exactly the "time until followers see it" you want to alert on.

**The read path (green):** the feed service reads the user's precomputed list, pulls recent posts from the big accounts they follow, merges by post id, takes the top 20 after the cursor, hydrates the bodies from the post cache, and returns them.

## Deep dives

**Read-your-writes.** The author must see their own post immediately, even if fan-out is behind. Write it into the author's own feed synchronously in the post request, or have the feed service always merge in the author's latest posts. [Read consistency](info:read-consistency) covers this guarantee.

**Ranking.** A chronological feed is a merge. A ranked feed is a pipeline: gather a few hundred candidates (the merge above), score each with features such as recency, affinity with the author and engagement, then return the top. Rankers with models cost tens to hundreds of milliseconds, so the candidate set must stay small to fit the 300 ms budget.

**Inactive users.** Don't fan out to users who haven't opened the app in 30 days. Build their feed with a pull when they return. In real networks this skips a large share of inserts.

**Unfollows and deletions.** Already-pushed ids linger in feed lists. Filter at read time: drop posts whose author the reader no longer follows, and posts marked deleted. Since hydration reads the post anyway, a deleted post is simply missing.

**Celebrity follower lists.** Even with pull for reading, a big account's *follower list* is huge. Paginate it, and spread one author's fan-out across many workers by follower range.

**Media.** Images and video go through object storage and a CDN. The feed only carries references.

## Failure modes

| Failure | Effect | Mitigation |
|---|---|---|
| Fan-out workers lag | Followers see posts late | Alert on consumer lag; add workers; the author still sees their own post |
| Feed store (Redis) down | Precomputed lists unavailable | Fall back to pull for the reader: slower but correct; rebuild lists from the posts store |
| Duplicate events | Same post pushed twice | Sorted-set insert is idempotent |
| A celebrity posts during an incident | Could cause a write storm | Celebrities are pulled; no storm |
| Post cache cold after a restart | Slow hydration, database load | Warm the cache with recent posts; coalesce misses |

## Trade-offs

- **Write cost vs. read latency:** push makes reads cheap and writes spiky; pull is the reverse.
- **Freshness vs. load:** fan-out takes seconds; that's the price of cheap reads.
- **Ids vs. content in feeds:** smaller, edit-friendly feeds vs. an extra hydration lookup.
- **Cap vs. completeness:** 800 ids per user bounds memory; deep scrolling falls back to slower reads.
- **Ranking quality vs. latency:** more candidates and a bigger model vs. the 300 ms budget.

## In the interview

**The first five minutes.** Clarify chronological or ranked, the latency target, and how big the biggest accounts are. Say the numbers: about 100 million feed inserts a day if everything is pushed, but one post from a top account means a million inserts. Say the conclusion: "the average is easy; the problem is the skew, so I'll bound the worst case with a hybrid."

**A 45-minute plan.** In minutes: requirements and the skewed follower numbers (0 to 6); API and data model (6 to 12); push, pull or hybrid, the core decision (12 to 22); the architecture with the post path and the read path traced (22 to 28); deep dives on celebrities, pagination and ranking (28 to 38); failure modes and trade-offs (38 to 43); questions (43 to 45).

**Three deep dives to expect:**

1. Push vs. pull vs. hybrid, and how you pick the threshold.
2. Pagination while new posts arrive (cursors) and read-your-writes for the author.
3. What happens when fan-out falls behind, or the feed store is lost.

**Trade-offs to name:** write cost vs. read latency, ids vs. content, staleness vs. load.

**Common mistakes:**

- Claiming the hybrid saves most of the write load (it bounds the worst case; the average barely moves).
- Storing full post bodies in every feed.
- Offset pagination.
- Forgetting that the author must see their own post at once.

## Summary

- The design is driven by the skew of the follower distribution: in our simulation, the top 1% of accounts held half of all follow edges.
- Push makes reads cheap and causes write storms for big accounts; pull makes writes cheap and reads unbounded.
- A hybrid pushes for ordinary accounts and pulls for the few big ones; its value is bounding the worst case, not cutting the average.
- Feeds store capped lists of time-sortable ids, hydrated from a post cache; fan-out workers are idempotent queue consumers.
- Use cursor pagination and give authors read-your-writes on their own posts.
