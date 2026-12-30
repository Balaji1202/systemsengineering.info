importance: 5

---

# Negative caching meets the herd

With a pool of 300 connections, `getNegative` still sent 300 queries to the database: the first round of requests for nonexistent ids all missed together, before any "doesn't exist" marker was written.

Write `getBoth(String id)`, which combines negative caching with request coalescing. Before you run it, predict how many database hits three rounds of 300 requests over five missing ids will cause. Then add it to [the whole `CacheLab.java`](info:caching-patterns#the-whole-program), with a third penetration run that uses `getBoth`, and check your prediction with pools of 300 and 8.
