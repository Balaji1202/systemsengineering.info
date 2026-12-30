`ab` with `-c 50` keeps exactly 50 requests in flight. When the server is saturated, each of the 50 waits its turn for one of the 2 connections, so latency rises only to about 50 × (time per request) / 2, a few tens of milliseconds, and `ab` reports a throughput close to the server's ceiling. It looks like a healthy, busy server.

`LoadGen` at a rate above that ceiling keeps sending on schedule. Requests arrive faster than they leave, the queue in front of the pool grows for the whole test, and latency measured from the intended send time keeps climbing; run long enough and requests start waiting past `POOL_TIMEOUT_MS` and failing.

Our two runs, one after the other against the same warmed-up API:

```
ab -c 50        : 3,257 requests per second, 0 failed, p50 15 ms, p99 22 ms
LoadGen 3,500/s : achieved 3,129 per second, p50 327.8 ms, p99 664.0 ms
```

Offering just 7% more than `ab` measured made the median twenty times worse.

Both tools measured the same server correctly *for their model*. The difference is who waits: in `ab`, the 51st "user" politely waits for a free slot before sending, so its delay is never recorded. Real users don't wait for each other, which is why the open-loop picture is the one to believe. This is coordinated omission.
