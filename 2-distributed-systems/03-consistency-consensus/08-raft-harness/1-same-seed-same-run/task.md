importance: 4

---

# Same seed, same run

Determinism is the whole point of the simulation, so test it. Write `Determinism.java` that, for a given seed, elects a leader, submits 50 writes, crashes the leader, waits for a new one, and submits 50 more. Print a fingerprint of the run: the final leader, its term, the virtual time and the number of messages sent. Run seeds 1, 1, 2, 2.

Then break determinism on purpose: in `Network.deliver`, take the delay from `ThreadLocalRandom.current()` instead of `sim.random`. What happens to the fingerprints, and why would that make a failing chaos run useless?
