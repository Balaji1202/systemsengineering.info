**New numbers.**

| Quantity | Before | After |
|---|---|---|
| Fetch rate | ~1,650/s | ~16,500/s |
| Bandwidth | ~165 MB/s (1.3 Gbit/s) | ~1.65 GB/s (13 Gbit/s) |
| In flight (500 ms fetches) | ~825 | ~8,250, plan for tens of thousands |
| Content per crawl | 100 TB | 1 PB raw, ~300 TB compressed |
| Bloom filter at 10 bits/URL | 12.5 GB | 125 GB |
| Frontier | ~1 TB | ~10 TB |

**What changes:**

- **Bandwidth and network placement.** 13 Gbit/s sustained is a real line item. Fetchers spread across several regions, close to the sites they crawl, which also cuts fetch latency and therefore the number of connections in flight.
- **The seen-filter is partitioned for real.** 125 GB doesn't fit on one machine comfortably; since the frontier is already partitioned by host hash, each partition keeps the filter for its own hosts (a few GB each across dozens of partitions). The check is local: the link extractor routes each URL to the partition that owns its host, the same routing as enqueueing.
- **DNS.** 16,500 lookups per second without caching would hammer resolvers. Run your own caching resolvers and cache per host in the fetchers.
- **Storage.** A petabyte per crawl means keeping only changed content: store a page only when its fingerprint differs from the last fetch, and age out old versions.

**What doesn't change:** politeness per host. Ten times the budget doesn't let you hit any single site harder. Most of the extra capacity goes to more hosts and more frequent recrawls of important pages, not faster crawling of big sites. The frontier design, leases and failure handling stay the same; there are just more partitions.
