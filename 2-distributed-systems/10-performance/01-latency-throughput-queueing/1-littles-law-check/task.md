importance: 5

---

# Is it queuing?

An order service handles 300 requests per second with a mean latency of 120 ms. It runs on one instance with a pool of 20 worker threads, and each request holds a thread for its whole duration.

1. How many requests are in flight on average? Is the service queuing for threads?
2. Marketing expects traffic to double to 600 requests per second. What happens if nothing changes?
3. Which metrics would you look at to confirm your answer?
