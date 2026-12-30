From the host, `sleep` is an ordinary process with an ordinary PID:

```bash
ps -e -o pid,ppid,args | grep '[s]leep 600'
```

```
      2       1 unshare --pid --fork --mount-proc sleep 600
      4       2 sleep 600
```

Here the host PID is 4 (yours will differ). Its parent is `unshare`, which forked it into the new namespace.

The kernel records every PID a process has, one per nested PID namespace, in `/proc/<pid>/status`:

```bash
grep NSpid /proc/4/status
```

```
NSpid:	4	1
```

PID 4 on the host, PID 1 inside.

To look inside, enter its PID and mount namespaces with `nsenter`. You need the mount namespace too, because `--mount-proc` gave the namespace its own `/proc`, and `ps` reads that:

```bash
nsenter --target 4 --pid --mount ps -o pid,args
```

```
    PID COMMAND
      1 sleep 600
      2 ps -o pid,args
```

Inside, `sleep` is PID 1 and `ps` joined it as PID 2. This is what `docker exec` does under the hood: it starts a new process in the namespaces of a running container.
