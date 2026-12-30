**1. The numbers** (1 million series):

| Interval | Samples/s | Raw storage per day |
|---|---|---|
| 60 s | ~16,700 | ~2.2 GB |
| 10 s | 100,000 | ~13 GB |
| 1 s | 1,000,000 | ~130 GB |

With 15 days of raw retention and 3 replicas, the raw tier goes from about 0.6 TB to about 5.8 TB.

**2. What else changes:**

- **Ingest:** 1 million samples per second means ten times the ingester CPU, network and Kafka throughput.
- **Scrape load on services:** every service renders its whole `/metrics` page every second instead of every ten. For a service with thousands of series, that's a measurable CPU cost on the production path.
- **Queries:** a 24-hour graph at raw resolution reads 86,400 points per series instead of 8,640; dashboards slow down unless they use downsampled data or recording rules.
- **Compression gets slightly better** per sample (more regular timestamps, values closer together), but not nearly enough to offset 10x.

**3. A cheaper answer:**

- **Histograms already capture spikes in latency**: a 10-second scrape of histogram buckets counts every slow request, even if the spike lasted 200 ms. Spikes vanish only from gauges and from averages.
- For the few metrics where short spikes matter (queue depth, CPU throttling), scrape **only those** at 1 s, or have the service export a **max over the interval** alongside the current value.
- For incident investigation, raise resolution temporarily for one service, then turn it back down.

The general principle: resolution is a cost lever, so spend it on specific metrics where it changes a decision, not on everything ([Capacity planning](info:capacity-planning)).
