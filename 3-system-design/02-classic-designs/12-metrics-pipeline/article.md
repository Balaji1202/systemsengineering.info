# A metrics and logging pipeline

Dashboards such as Grafana or Datadog show request rates, error rates, and latency for every service. This design is the system behind them: it takes in millions of data points per second from thousands of services, stores them cheaply, answers queries in seconds, and wakes someone up when things go wrong.

It brings together much of what came before: queues as buffers, write-ahead logs and immutable files, partitioning, percentiles, and the RED metrics from [Observability](info:observability-red). It also has an unusual requirement. The pipeline must be **more reliable than the systems it watches**, and it must never be the reason they fail.

## Requirements

**Functional:**

- Collect **metrics** (numbers over time, such as request counts and latency histograms) and **logs** (text events) from all services.
- Query metrics by labels with aggregation ("p99 latency of the `api` service, by route, over the last hour").
- Search logs by fields and text.
- Evaluate alert rules and route alerts to the right on-call person.
- Keep data for different periods: detailed recent data, coarser old data.

**Non-functional:**

- **Telemetry must never block or crash an application.** Losing some telemetry is acceptable; an outage caused by telemetry isn't.
- Dashboard queries return in a few seconds.
- Cost is a first-class requirement: telemetry volume grows with every service, and without control it can cost more than the product.
- Teams share the platform, and one team's mistake mustn't take it down for everyone.
- Alerting keeps working when the main store is down.

**Out of scope:** distributed tracing in depth (we'll touch on it), and the visualization UI.

## Estimates

**Metrics.** 5,000 servers, each exposing 200 series, scraped every 10 seconds:

| Quantity | Estimate |
|---|---|
| Samples | 5,000 × 200 / 10 s = **100,000 samples/s** |
| Raw sample size | 16 bytes (8-byte timestamp + 8-byte value) |
| Compressed | about **1 to 2 bytes** per sample with time-series encodings |
| Storage per day | 100,000 × 1.5 B × 86,400 ≈ **13 GB/day**, about 4.7 TB/year |

The compression comes from regularity: timestamps arrive at fixed intervals, so storing the difference of differences (usually zero) takes a bit or two, and consecutive values are often equal or close, so XOR-ing each value with the previous one leaves mostly zero bits. Facebook's Gorilla paper reported about 1.4 bytes per sample on their data with these two tricks; your data will differ, so measure.

**Logs.** The same 5,000 servers, each writing 200 lines per second of 300 bytes:

| Quantity | Estimate |
|---|---|
| Ingest | 5,000 × 200 × 300 B = **300 MB/s** |
| Per day | **about 26 TB/day** before compression and replication |

The conclusion: logs are **three orders of magnitude** bigger than metrics. Metrics design is about the data model and query speed; log design is mostly about **volume control**. And both are write-heavy: data is written once and most of it is never read.

## API

```text
Ingest (from agents, batched and compressed):
  POST /v1/metrics   [{series: {__name__: "http_requests_total", service: "api", route: "/orders", code: "200"},
                       samples: [[1798675200000, 18234], ...]}, ...]
  POST /v1/logs      [{ts: "...", service: "api", level: "error", trace_id: "4bf9...", msg: "...", fields: {...}}, ...]

Query:
  GET /v1/query?q=histogram_quantile(0.99, sum by (le, route) (rate(http_request_seconds_bucket{service="api"}[5m])))
                &start=...&end=...&step=60s
  GET /v1/logs/search?service=api&level=error&trace_id=4bf9...&from=...&to=...

Alerts:
  rule: alert if p99 latency of api > 500 ms for 10 minutes -> route to team "checkout", severity page
```

The query language in the example is PromQL, the de facto standard for metrics; the design doesn't depend on it.

**Pull or push?** Prometheus-style systems **pull**: the collector scrapes each service's `/metrics` endpoint on a schedule. That gives you control over the rate, and a failed scrape is itself a signal ("target down"). **Push** suits short-lived jobs and serverless functions that may not exist when the scraper comes by. Large setups combine them: an agent on every host scrapes the local services (pull) and forwards batches to the central backend (push). That's what the API above receives.

## The core decision: what to keep

Every other choice follows from deciding how much data you keep, at what detail, for how long. Three levers.

### Cardinality

A **series** is a metric name plus one particular combination of label values:

```text
http_requests_total{service="api", route="/orders", code="200"}
http_requests_total{service="api", route="/orders", code="500"}
```

Each series costs memory in the ingesters (an in-memory chunk being filled), an entry in the index, and its own compressed stream on disk. The number of series, the **cardinality**, is what drives cost, not the number of samples.

Cardinality multiplies. 20 routes × 5 status codes × 50 instances = 5,000 series for one metric: fine. Add a `user_id` label with a million users and it becomes 5 billion. That's the classic way to take down a metrics system: one innocent-looking label on one metric.

```warn header="Never put unbounded values in labels"
User ids, order ids, request ids, full URLs with ids in the path, email addresses, error messages: each creates a new series per distinct value. Put them in logs or traces, which are built for high-cardinality data, and keep metric labels to small, fixed sets (route templates such as `/orders/{id}`, status code classes, region).
```

Enforce it, don't just document it: the agent and the ingesters apply **per-tenant limits on active series**, reject new series beyond the limit, and report the offending metric and label to its owner.

### Resolution and retention

Nobody needs 10-second resolution from last March. **Downsample** as data ages:

| Age | Resolution | Storage per day of data |
|---|---|---|
| 0 to 15 days | raw, 10 s | ~13 GB |
| 15 to 90 days | 5-minute aggregates | ~1.7 GB |
| 90 days to 2 years | 1-hour aggregates | ~150 MB |

An aggregate keeps four values per interval (min, max, sum and count; histogram buckets are summed), so averages and rates can still be computed correctly from it. With 1 million series (5,000 servers × 200), 5-minute aggregates are 1M × 288 × 4 values × ~1.5 B ≈ 1.7 GB per day. Downsampling also makes long-range queries fast: a year of hourly data is 8,760 points per series instead of 3 million. **Recording rules** precompute the expensive queries that dashboards run over and over, such as the p99 per service, into new, small series.

### Log volume

The cheapest log line is the one you never send. Control volume at the agent, before data crosses the network:

- **Levels:** `debug` is off in production by default, or sampled (keep 1 in 100).
- **Drop noise:** health-check access logs, repeated identical lines (keep one, count the rest).
- **Structure:** JSON with a fixed set of fields (`service`, `level`, `trace_id`, `request_id`, `msg`). Structured logs are cheaper to index and can be aggregated; free text can only be grepped.
- **Don't log payloads.** Request and response bodies are huge, and they're where secrets and personal data hide.

## Data model

**Metrics storage.** A time-series database is a specialized storage engine ([Storage engines](info:storage-engines)):

- Incoming samples are appended to an in-memory chunk per series and to a **write-ahead log**, so a crash loses nothing that was acknowledged ([Crash safety](info:crash-safety)).
- Every couple of hours, the in-memory chunks are written as an **immutable block** covering that time range, with its own index from label values to series. Later, blocks are merged into bigger ones and downsampled.
- Data is partitioned by time (blocks) and by series (a hash of the series labels decides which ingester owns it), and replicated two or three times.

**Log storage.** There are two schools:

- **Index everything:** every field and every word is indexed. Any search is fast, and storage and indexing cost several times the raw data ([Full-text search](info:full-text-search)).
- **Index only labels:** index a few fields (`service`, `level`, `host`), store the log lines as compressed chunks in object storage, and scan the chunks that match the labels at query time. Much cheaper to ingest and store; content searches over long ranges are slower.

Columnar stores are a middle path that's very good at aggregations over structured logs ([OLTP and OLAP](info:oltp-olap)).

```smart header="Today's tools"
For metrics, Prometheus stores data this way on a single node; Thanos, Cortex and Mimir scale it out by shipping blocks to object storage, and VictoriaMetrics and ClickHouse take their own variants of the same ideas. For logs, Elasticsearch and OpenSearch index everything, Loki indexes only labels, and ClickHouse is the usual columnar choice.
```

## Architecture

![Metrics and logging pipeline](metrics-pipeline-architecture.svg)

- **The node agent** runs on every host. For metrics, it scrapes local services, adds labels such as `host` and `region`, enforces cardinality limits and batches. For logs, it tails the container output, parses JSON, **redacts secrets and personal data before anything leaves the host** ([Secrets management](info:secrets-management)), samples and drops noise.
- **A buffer** (Kafka) between agents and the backend absorbs bursts and lets the backend be upgraded or fall behind without losing data ([Message queues](info:message-queues), [The log abstraction](info:log-abstraction)). Partition metrics by series hash, so each ingester consumes the partitions for the series it owns.
- **Ingesters** build in-memory chunks and write blocks; **queries** fan out to the ingesters (recent data) and the block store (older data) and merge the results. Fan-out means the slowest shard sets the query time, which is the tail-latency problem from [Scalability and percentiles](info:scalability-percentiles).
- **The alerting path** (green) evaluates rules on a schedule and routes alerts: deduplicating, grouping related alerts into one page, silencing during maintenance, and inhibiting symptoms when the cause already fired ("database down" suppresses fifty "API errors" alerts).

## Deep dives

**The agent must never hurt the host.** The logging call inside the application writes to stdout or a local file and returns; it never waits on the network. The agent reads from there with a **bounded** buffer in memory (spilling to a bounded file on disk). When the buffer is full, it drops: low-priority data first (debug, then info), and it counts what it dropped, which is a metric of its own. The agent runs with CPU and memory limits, so a bug in it can't starve the application.

**Percentiles don't add up.** A dashboard showing p99 for a service with three instances must not average the instances' p99s ([Scalability and percentiles](info:scalability-percentiles)). The error is large: in a simulation with two healthy instances and one slow one that served under 3% of the requests, the average of the three p99s was 334 ms, while the true p99 was 189 ms. The slow instance got a third of the weight. Adding the instances' histogram buckets first and computing the percentile afterwards gave 192 ms, because **bucket counts can be added** across instances and time windows ([RED metrics](info:observability-red)). So the pipeline stores and merges histograms, never precomputed percentiles, and the accuracy depends on bucket boundaries placed around the latencies you care about, such as your SLO threshold ([SLOs](info:slos)).

**Monitoring the monitoring.** If the alerting path fails silently, every alert you have is gone, and nothing tells you. Two defenses. A **dead man's switch**: an alert that always fires, sent to an external service that pages you when it *stops* arriving. And **separate failure domains**: the alerting evaluator for critical alerts runs outside the clusters and regions it watches, with an out-of-band paging path. Test both by deliberately stopping the evaluator.

**Query protection.** A dashboard that everyone opens at 9 am, or one query over a year of raw data with a regex on every label, can overload the store for everybody. Limit the series and samples a query may touch, the time range at raw resolution, and the query time; cache results of repeated dashboard queries; and serve dashboards from recording rules.

**Late and out-of-order data.** Agents buffer during network blips and send old samples late. Accept samples within a bounded window (say an hour) and reject older ones, rather than rewriting immutable blocks. Logs are searched by their own timestamp (event time), not by when they arrived. Stream processors formalize this with watermarks; see [Stream processing](info:stream-processing) if you want to go further.

**Traces tie it together.** A trace id in every log line and **exemplars** (a sample trace id attached to a histogram bucket) let you jump from "p99 spiked at 10:42" to one slow request's trace and its logs ([Tracing](https://balaji1202.github.io/java.info/tracing.html)). Keeping every trace is unaffordable, so sample: a fixed 1% at the start of each request, or **tail-based** sampling that decides after the request finishes and keeps all errors and slow requests.

**Multi-tenancy and cost.** Per-team quotas on active series and log bytes per day, a dashboard showing each team its usage and cost, and isolation so one team's heavy query runs in its own query capacity. Telemetry cost behaves like cloud cost: it only stays under control when the people who generate it can see it ([Managed services and cost](info:managed-services-cost)).

## Failure modes

| Failure | Effect | Mitigation |
|---|---|---|
| Backend down or slow | Data piles up at agents | Kafka buffers; agents keep bounded buffers and drop low-priority data first; applications are unaffected |
| An ingester dies | Its series stop updating | Replicated series, WAL replay on restart, the buffer retains data |
| Cardinality explosion | Ingester memory blows up | Per-tenant series limits reject new series; alert the metric's owner |
| A huge query | Store overloaded for everyone | Query limits, timeouts, caching, recording rules |
| Agent crash-loops | Burns CPU on production hosts | Resource limits on the agent; alert on agent restarts |
| Alerting stack down | Silence, no pages | Dead man's switch to an external service; out-of-band paging |
| Secrets in logs | Credentials leaked to everyone with log access | Redaction at the agent; restricted access; treat it as an incident |

## Trade-offs

- **Resolution vs. cost:** scrape interval, retention and downsampling decide the bill.
- **Index-everything vs. label-only logs:** fast arbitrary search vs. a fraction of the cost.
- **Pull vs. push:** control and up/down signal vs. support for short-lived jobs.
- **Completeness vs. protecting applications:** the pipeline drops data rather than block.
- **Sampling vs. completeness for traces:** tail-based sampling keeps the interesting ones, at the cost of buffering every trace until it finishes.
- **Strict cardinality limits vs. developer convenience:** a rejected metric annoys one team; an unlimited one can take down the platform for all.

## In the interview

**The first five minutes.** Clarify: metrics, logs, or both? How many hosts, how many series, scrape interval, retention? Then the numbers: 100,000 samples per second, ~13 GB per day for metrics; 300 MB/s, ~26 TB per day for logs. Say the conclusion: "logs cost a thousand times more than metrics, so log design is volume control; metrics design is about cardinality; and nothing in the pipeline may ever block an application."

**A 45-minute plan.** In minutes: requirements and the metrics-versus-logs numbers (0 to 6); the data model and API (6 to 10); the core decision on cardinality and volume control (10 to 18); the metrics and logs pipelines on the drawing (18 to 26); deep dives on percentiles, alerting independence and backpressure (26 to 38); failure modes and trade-offs (38 to 43); questions (43 to 45).

**Three deep dives to expect:**

1. What happens when someone adds `user_id` as a label? (Cardinality; limits at ingestion.)
2. How do you show p99 across 50 instances? (Histograms with mergeable buckets, never averaged percentiles.)
3. What if the monitoring system itself fails? (Bounded buffers that drop, a dead man's switch, alerting in a separate failure domain.)

**Trade-offs to name:** resolution vs. cost, indexed vs. label-only logs, dropping data vs. blocking applications.

**Common mistakes:**

- Treating metrics and logs as one pipeline with one storage choice.
- Averaging percentiles across instances.
- Letting the application's logging call block on the network.
- Putting the only alerting path inside the system it watches.

## Summary

- Logs are about a thousand times bigger than metrics, so log design is mostly volume control: levels, sampling, structure, dropping noise at the agent.
- For metrics, cardinality (distinct label combinations) drives cost; keep unbounded values out of labels and enforce series limits at ingestion.
- A time-series store uses a WAL, in-memory chunks, immutable time blocks and downsampling, partitioned by series and replicated.
- Export histograms, not percentiles: buckets merge across instances; averaged percentiles can be off by a factor of two.
- Telemetry must never block applications, and alerting must survive the failure of everything else: bounded buffers that drop, a dead man's switch, separate failure domains.
