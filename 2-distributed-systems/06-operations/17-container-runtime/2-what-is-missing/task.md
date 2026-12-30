importance: 4

---

# Escape the toy

For each of these, explain why the toy runtime doesn't stop it, and which mechanism a production runtime uses instead:

1. The workload creates a device file with `mknod` for the host's disk and reads it directly.
2. The workload calls `chroot` again in a clever way and ends up in the host's root directory.
3. The workload runs as UID 0, and finds a kernel bug in a rarely used system call.
4. The workload wants to call another service on the network.
