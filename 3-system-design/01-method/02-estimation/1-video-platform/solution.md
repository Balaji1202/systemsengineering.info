**Egress (what viewers download).**

- Viewing time: 20M × 30 min = 600 million minutes = 3.6 × 10¹⁰ seconds of video a day.
- Bits: 3.6 × 10¹⁰ s × 3 × 10⁶ bit/s ≈ 1.1 × 10¹⁷ bits ≈ 1.35 × 10¹⁶ bytes ≈ **13.5 PB a day**.
- Average rate: 1.1 × 10¹⁷ bits / 86,400 s ≈ **1.25 Tbit/s**. Peak (×3 for the evening): **~4 Tbit/s**.

Conclusion: no data center serves this from its own uplinks. Video must be served from a **CDN** with caches close to viewers; the origin only fills cache misses.

**Storage.**

- Per upload: 200 MB original + 1.5 × 200 MB renditions = 500 MB.
- Per day: 500,000 × 500 MB = **250 TB a day**.
- Per year: ~**90 PB**, before any replication or erasure coding.

Conclusion: storage cost dominates the budget. Store in an **object store**, move old and unpopular videos to colder, cheaper tiers, and question whether every rendition must be kept forever (they can be regenerated from the original).

**Uploads.**

- 500,000 uploads × 200 MB = 100 TB a day ≈ 1.2 GB/s ≈ **~10 Gbit/s** average.
- Upload requests: 500,000 / 86,400 ≈ 6 per second.

Conclusion: the request rate is tiny, but each upload is large and slow. Use **resumable, chunked uploads directly to the object store** with signed URLs, and transcode **asynchronously** with a queue of jobs ([A reliable job worker](info:job-worker)).

The striking result: egress is more than 100 times the ingest, and storage grows by 90 PB a year while the request rates that most designs worry about are small.
