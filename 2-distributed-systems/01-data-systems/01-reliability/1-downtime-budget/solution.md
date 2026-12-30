1. A 30-day month has 30 × 24 × 60 = 43,200 minutes. The budget is 0.05% of that: 43,200 × 0.0005 = **21.6 minutes**.

2. The three are in series: the request fails if any one fails. 0.9995³ ≈ 0.9985, so **about 99.85%**, roughly 65 minutes of downtime a month. The API can't meet a 99.95% target while it depends on three things that are each only 99.95% available. You'd need more reliable dependencies, or to take some of them off the critical path (for example, accept the order and charge the card asynchronously).

3. 9 + 14 = 23 minutes, which is **over** the 21.6-minute budget. The two incidents also illustrate the two kinds of fault: the deploy was a software fault (correlated across all instances), the failover a hardware or infrastructure fault that redundancy turned from an outage into a 14-minute blip.
