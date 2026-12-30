importance: 4

---

# Who sent the 504?

A mobile app calls `POST https://api.example.com/orders`. The path is: app (timeout 15 s), cloud load balancer (idle timeout 60 s), ingress controller (proxy read timeout 30 s), the `orders` pods (no request timeout), which call the payments service (client timeout 45 s).

Payments becomes very slow, taking about 50 seconds per call.

1. What does the user see, after how long, and what happens to the order request on the server side?
2. Which component logs a 504, and after how long?
3. Propose a consistent set of timeouts, and say what the orders service should do when payments is slow.
