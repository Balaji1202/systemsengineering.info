**1. Writes are fine; that's the point of the hybrid.** The celebrity is above the threshold, so a post is one insert into the posts store and no fan-out at all. Without the hybrid it would be 50 million inserts per post, 500 million a day from one account: at several thousand inserts per second per worker, hours of backlog that delay everyone's posts.

On the read path, every follower's feed request now pulls "recent posts by the celebrity". That's one partition of the posts store being read by millions of readers: a **hot key**. Cache each big account's recent timeline (the latest few hundred post ids) in memory in the feed service and in Redis, refreshed on each new post. It changes ten times a day and is read millions of times: a perfect cache entry ([Caching patterns](info:caching-patterns)).

**2. Thirty pulls per request add up.** Each pulled timeline is a cache lookup; in parallel, 30 lookups cost about the slowest one, and the slowest of 30 is where [tail latency](info:tail-latency) bites. Options:

- **Raise the threshold, or make it relative.** If many users follow many big accounts, push to accounts up to 100,000 or 1 million followers and pull only for the truly huge ones. The write storm per post grows, but stays bounded.
- **Push to active followers only.** For a big account, push to the followers who opened the app in the last day (often a small fraction) and let the rest pull when they return. The fan-out per post becomes "active followers", far smaller than "all followers".
- **Fetch all pulled timelines in one batch** (`MGET` or a pipeline) instead of 30 calls.

Say which you'd measure first: the distribution of "big accounts followed per reader", the same way the article measured follower counts.
