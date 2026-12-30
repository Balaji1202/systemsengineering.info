importance: 5

---

# Keep CPU work off the carriers

Change `BlockServer` so that, with virtual threads, ten simultaneous `/report` requests no longer delay `/health`.

Run the reports on a fixed pool of platform threads, half as many as there are cores, and have the handler wait for the result. Measure `/health` during ten reports again, and also how long the ten reports take in total. What did you trade?
