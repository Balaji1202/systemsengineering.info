importance: 4

---

# Limit descriptors and file size

The runner sets no limit on open file descriptors or on the size of a single file. Add both (256 descriptors, 1 MB per file) without giving the untrusted code a way to raise them, and attack them: open descriptors until it fails, write a 3 MB file, and create a 1 GB sparse file by seeking.

Hint: resource limits (`RLIMIT_NOFILE`, `RLIMIT_FSIZE`) are inherited across `exec`, and the hard limit can only be lowered by an unprivileged process.
