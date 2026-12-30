**Problems**

- **No requirements.** We don't know photo sizes, uploads per day, who sees what, or how fast a photo must appear. Every later choice is unanchored.
- **No numbers.** Cassandra and Kafka may be unnecessary. Without an estimate, nobody can tell whether one Postgres and an object store would do.
- **Technology before design.** The first sentence names six products. Boxes should follow from requirements and numbers, not precede them.
- **Breadth instead of depth.** 23 minutes on endpoints of every service is level 1 everywhere and level 3 nowhere.
- **A database debate in a vacuum.** Comparing products without the access patterns is opinion, not design.
- **Failure thinking only when forced, and shallow.** "We'd retry" doesn't say what is retried, whether the retry is idempotent, or what happens to half-uploaded bytes.

**The same 45 minutes, restructured**

- **0 to 5:** requirements. Upload, view a feed, follow; photos up to 20 MB; a photo is visible to followers within seconds; out of scope: video, comments.
- **5 to 8:** numbers. Say 10 million uploads a day × 2 MB ≈ 20 TB a day of photo bytes, ~120 uploads per second, reads 50 times that. Conclusion: bytes go to an object store and a CDN; metadata is small.
- **8 to 13:** API and data. Upload via a signed URL, then a "commit" call; photo metadata table; follows table.
- **13 to 20:** architecture, with one upload and one feed read traced.
- **20 to 35:** deep dives: resumable uploads and what "upload failed halfway" means (chunks, idempotent commit, garbage-collecting orphans), the feed fan-out ([News feed](info:news-feed)), and serving images (CDN, thumbnails generated asynchronously).
- **35 to 42:** failures and trade-offs, component by component.
- **42 to 45:** operations: metrics, cost of storage, rollout.

The database question gets one sentence in the data-model step, justified by the access patterns.
