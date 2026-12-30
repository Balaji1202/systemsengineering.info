A typical run:

```
attack             status       exit      ms  output (first 70 chars)
sleep forever      timeout       137    3055    [0 bytes]
read environment   ok              0      55  HOSTNAME=2fdecc6a4a20 SHLVL=1 HOME=/home PATH=/usr/local/sbin:/usr/loc  [211 bytes]
deep recursion     exit          139      69    [0 bytes]
dot-dot paths      ok              0      59  sh: can't create /tmp/../bin/evil2: Read-only file system bin dev etc   [110 bytes]
thread of sleeps   exit            2      65  sh: can't fork: Resource temporarily unavailable  [48 bytes]
```

1. **Timeout.** Sleeping uses no CPU or memory, so only the wall-clock limit catches it. This is why a CPU quota alone isn't a time limit.
2. **Allowed, and harmless here.** The container sees only what Docker sets by default (hostname, `HOME`, `PATH`); the supervisor's own environment isn't passed in. The day someone adds `-e DATABASE_URL=...` "just for one tool", this attack becomes a data leak, which is why it belongs in the suite.
3. **Contained crash.** The shell overflowed its stack and died with signal 11 (exit 139), long before the memory limit. Note the classification: `exit` with 139, not `oom-killed`; your metrics should tell them apart.
4. **Read-only root.** `..` is resolved by the kernel, so `/tmp/../bin` is `/bin`, which is read-only. The listing shows the container's own small root, not the host's.
5. **Process limit.** The shell plus its children hit `pids-limit 20` before 30 sleeps started.
