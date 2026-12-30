importance: 3

---

# The garbage collector's race

The garbage collector finds chunk `sha256:1b4f...` with `ref_count = 0` for longer than the grace period. It's about to delete it from the object store. At the same moment, a user on another device uploads a file that happens to contain that same chunk: the `check` call says "we have it", so the client doesn't upload it, and then commits.

Describe exactly how this loses data, and fix it.
