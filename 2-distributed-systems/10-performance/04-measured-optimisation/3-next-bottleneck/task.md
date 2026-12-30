importance: 3

---

# Is the next fix worth it?

After the four fixes, the service handles about 31,700 requests per second with 8 workers, and the handler takes about 31 µs of each request's 250 µs.

A colleague finds a way to make the handler another 3 times faster. Another proposes switching the HTTP server, which they estimate would cut the non-handler part of each request by a third.

Estimate the new throughput for each change with Amdahl's law. Which would you try first, and what would you measure before deciding at all?
