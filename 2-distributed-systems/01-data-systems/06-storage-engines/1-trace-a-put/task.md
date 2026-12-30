importance: 4

---

# Where can a write be lost?

Trace `put("user:7", "ada")` through a B-tree engine and through an LSM engine. For each step, say whether the data is in memory only, in the OS cache, or durable on disk.

For each engine, at which point is it safe to tell the client "saved"? What could go wrong if the client is told earlier?
