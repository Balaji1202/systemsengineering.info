Transfer time is `bytes × 8 / bandwidth`.

1. At 1 Gbit/s: uncompressed takes `716,000 × 8 / 10⁹ ≈ 5.7 ms`; level 1 takes 1.6 ms of transfer plus 2.3 ms of CPU, about 3.9 ms: a small win. Level 9: 1.2 ms plus 14 ms, about 15 ms: **slower** than not compressing. Inside a data center, low levels or no compression; there, egress fees between zones can still justify level 1.

2. At 5 Mbit/s: uncompressed ≈ 1,146 ms; level 1 ≈ 310 ms + 2.3 ms; level 9 ≈ 242 ms + 14 ms ≈ 256 ms. Both win big; level 9 is about 55 ms better than level 1 here, at six times the CPU.

3. Level 1: `2,000 × 2.3 ms = 4.6` CPU-seconds per second, about **5 cores**. Level 9: `2,000 × 14 ms = 28` cores. For a mixed audience, level 1 (or 4) on dynamic responses is the reasonable default; and if the list rarely changes, compress it once and serve the stored gzipped bytes (with an `ETag`), which costs almost no CPU per request at any level.
