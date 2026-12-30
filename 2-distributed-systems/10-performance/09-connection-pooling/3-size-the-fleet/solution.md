1. Little's law: `3,000 × 0.004 = 12` connections busy on average across the whole fleet. Bursts can double or triple that for short periods.

2. The database can usefully run about 16 to 32 queries at once (2 to 4 times its 8 cores). Spread over 12 instances, a pool of **2 to 3 per instance** covers the average load (1 per instance) with headroom for bursts. With a pool of 3, the total is 36 normally and 48 during a deploy, well under 200 and close to what the database can actually run.

   If 3 is too small to absorb one instance's bursts (requests are not spread evenly), give each instance a bigger pool of connections to **PgBouncer** instead, and let PgBouncer hold, say, 24 server connections in transaction mode.

3. 12 instances × 50 = 600 connections, 800 during a deploy. The database refuses everything past 200 (`too many clients`), so instances fail to start or fail at random. Even below the limit, letting 200 queries run at once on 8 cores lowers throughput and raises latency, as the article's pool sweep showed. "Bigger to be safe" is the unsafe choice.
