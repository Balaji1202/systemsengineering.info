importance: 2

---

# Where would a user namespace help?

The runner does its setup as real root and drops to `nobody` only at the very end. Explain what adding a **user namespace** (`unshare --user --map-root-user`, or a mapping to a range of unused host user ids) would change: what "root" means inside, which setup steps still work, and which class of bug it protects against.
