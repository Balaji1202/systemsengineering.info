1. Little's law: `L = λ × W = 300 × 0.12 = 36` requests in flight on average. Only 20 can hold a thread, so on average about 16 are waiting in the executor's queue. The 120 ms mean includes that waiting, so the actual work per request is shorter than 120 ms.

2. Double the arrivals into a pool that's already saturated and throughput can't double: the 20 threads already finish as many requests per second as they can. The queue grows for as long as 600 per second keep arriving, and latency grows with it, without limit, until clients time out or memory runs out. Little's law only holds for a stable system, and this one isn't stable any more.

   To serve 600 per second at the *current* work per request you need more threads (if the work is waiting on I/O and the downstream can take it), more instances, or less work per request. Before adding threads, check what the threads wait for: if it's a database with its own limit, more threads just move the queue there.

3. Saturation metrics: the executor's queue length and the time requests wait before a thread picks them up, the number of active threads against the pool size, and the latency of the service's downstream calls. Compare the server-side handler time with the total latency: the difference is waiting.
