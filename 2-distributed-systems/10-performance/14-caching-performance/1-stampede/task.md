importance: 5

---

# Reproduce the stampede

Write a program that sends 200 concurrent requests (virtual threads, all released at the same moment by a `CountDownLatch`) for one product that isn't in the cache yet. Loading it takes 100 ms and increments a counter of backend calls.

Run it once with "check, load, put" code and once with Caffeine's `cache.get(key, loader)`. Print the number of backend calls for each.
