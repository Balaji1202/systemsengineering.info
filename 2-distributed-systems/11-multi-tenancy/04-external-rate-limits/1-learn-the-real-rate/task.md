importance: 4

---

# Learn the real rate

In the fair scheduler from the article, Initech collected nine 429s for ten calls. After each 429 the bucket paused for a second, then went straight back to 3 calls per second, as if nothing had happened.

Make each tenant's bucket adapt:

- On a 429, halve the bucket's rate (but not below 0.2 per second).
- On each success, raise it a little (by 0.05 per second), up to the configured maximum.

Run the simulation again. How many 429s does Initech get now, and how long does it take? Is fewer 429s worth it?
