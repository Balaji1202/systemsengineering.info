1. The app gives up after **15 seconds** and shows an error. But nothing tells the server: the ingress keeps waiting, the pod keeps waiting on payments, and the payment may still complete later. The user, seeing an error, may retry and pay twice unless the request is idempotent ([Idempotency](https://balaji1202.github.io/aiengineering.info/idempotency.html) explains the keys that make retries safe).
2. The **ingress controller** returns a 504 after **30 seconds**, to a client that left 15 seconds earlier. The orders pod's call to payments is still waiting (45-second timeout), and finishes or fails at 45 seconds, long after anyone is listening. The orders pod's own logs show no error at 30 seconds, which makes the 504s confusing to investigate.
3. Make each hop's timeout shorter than the one in front of it, so the innermost component fails first and can respond with a meaningful error:
   - App: 15 s (it's the user's patience).
   - Load balancer: 60 s idle is fine; it's an upper bound for idle connections, not a request deadline.
   - Ingress: 12 s.
   - Orders request deadline: 10 s, enforced in the code.
   - Payments client: 3 to 5 s per attempt, with at most one retry, inside the 10-second budget.

   When payments is slow, orders should fail fast with a clear error, or accept the order as "payment pending" and finish the payment asynchronously. A circuit breaker ([Reliability patterns](info:reliability-patterns)) stops sending calls to a dependency that's failing, so that slow payments doesn't tie up every orders thread.
