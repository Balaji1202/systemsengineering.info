1. 50 million jobs is 50,000 thousands. 1,785 / 50,000 ≈ **0.036 per 1,000 jobs**.

2. Line by line, with jobs growing 4×:

   | Item | Before | After |
   |---|---|---|
   | Compute | 360 | 6 × 120 = 720 |
   | Postgres | 650 | 1,100 |
   | Redis | 100 | 100 |
   | Load balancer | 25 | 25 |
   | Object storage | 25 | 25 |
   | Data transfer out | 180 | 720 |
   | Cross-zone traffic | 100 | 400 |
   | NAT (45 hourly + 50 per TB) | 195 | 45 + 4 × 150 = 645 |
   | Logs and metrics | 150 | 150 |
   | **Total** | **1,785** | **3,885** |

   3,885 / 200,000 ≈ **0.019 per 1,000 jobs**.

3. Volume grew 4×, cost grew about 2.2×, so each job got cheaper: fixed costs (the load balancer, Redis, storage, the observability baseline) are spread over more jobs. But the traffic lines now make up 1,765 of the 3,885, nearly half, and they grow linearly with volume. That's where the next optimization belongs: VPC endpoints instead of NAT for cloud-service traffic, keeping chatty components in one zone, compressing payloads. The unit cost shows that; the total alone wouldn't.
