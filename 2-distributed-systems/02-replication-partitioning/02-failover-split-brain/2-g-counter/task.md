importance: 3

---

# A counter that merges

Three offline-capable replicas each count "likes" on a post. Any replica can increment while disconnected; when they reconnect, they exchange state and must agree on the total, no matter in which order, or how many times, they merge.

Show why "send my current count, keep the larger number" loses likes. Then write a `GCounter` class (a grow-only counter, one of the simplest CRDTs) with `increment()`, `value()`, and `merge(GCounter other)`, and a `main` that demonstrates two replicas converging.
