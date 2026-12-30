1. Little's law: L = λ × W = 500 × 15 = **7,500 open streams** ([latency, throughput and queueing](info:latency-throughput-queueing)).

2. Without failures, 7,500 / 2,500 = 3 instances. But after losing one of three zones, the remaining **two** zones must hold all 7,500 streams: 3,750 per zone, which needs 2 instances per zone (5,000 capacity). That's **6 instances**. Add headroom for rolling deploys (one instance per zone draining at a time) and growth: **3 per zone, 9 in total**, is a reasonable answer. The surviving-zone calculation is what most first answers miss.

3. The request rate is the same, but L doubles to **15,000 streams**, so capacity must double (about 18 instances with the same headroom). Nothing about requests per second changed, which is exactly why sizing a streaming proxy by RPS or CPU goes wrong. Also check: the per-team concurrency cap for that team, and that load balancer and provider connection limits allow twice the open connections.
