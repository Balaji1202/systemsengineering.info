1. If 83.6% of the CPU time disappears, each request costs 16.4% of what it did. When the CPU is the limit, throughput rises by at most `1 / 0.164` ≈ **6.1 times**.

2. It's an upper bound for three reasons. The fix still costs something: reading a precomputed key from an array isn't free. The share has sampling error, about a percentage point at 4,000 samples, and a point matters here: 82.6% gives 5.7 times, 84.6% gives 6.5 times. And the profile only covers the CPU spent in Java code. Time spent elsewhere (the kernel's socket work, the load generator on the same machine) doesn't shrink at all.

3. A typical run on a 10-core laptop (8 workers, 3 seconds warm-up, 8 seconds measured, interleaved):

```
no fixes:      3,027   2,857   2,635 req/s    p99 4.8-4.9 ms
sortkey only: 17,460  16,876  16,411 req/s    p99 0.8 ms
```

Paired run by run, the ratios are 5.8, 5.9, and 6.2: close to the bound. That's what a correct profile looks like. When the measured gain is much smaller than the prediction, something else is limiting the service, and the profile was answering a question that wasn't the bottleneck.

Write the prediction down **before** you run the experiment. Afterward it's too easy to explain any result.
