Possible rewrites (the numbers are choices; what matters is that there *are* numbers and a condition):

1. "At 2,000 `POST /jobs` per second, sustained for 10 minutes, p99 latency is under 100 ms and fewer than 0.1% of requests fail."
2. "At the target load, 99% of jobs with no delay start within 5 seconds of submission." This is measured by the age of the oldest waiting job, a metric we add in [Observability](info:observability-red).
3. "No accepted job is lost: in a test that kills a random worker every 30 seconds for an hour, every submitted job ends `succeeded` or `dead`, and each has exactly one recorded completion."
