importance: 3

---

# Add a time limit

Add a `TIMEOUT_S` option to `Mini`: if the workload runs longer than that many seconds, the supervisor kills it and the container exits with code 137. Without the variable, nothing changes.

Test it with `TIMEOUT_S=2` and the command `/bin/sh -c 'echo working; sleep 30; echo never'`. Think about which JDK classes the new code path needs after the `chroot`.
