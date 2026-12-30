importance: 4

---

# One process, two PIDs

In the lab container from the article, start a long-running process in a new PID namespace, in the background:

```bash
unshare --pid --fork --mount-proc sleep 600 &
```

1. Find the `sleep` process's PID as the host sees it.
2. Confirm, from the host, which PID it has inside its own namespace.
3. Run `ps` *inside* its namespace, without starting a new shell there.
