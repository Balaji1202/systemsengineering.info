Either tool answers the first two questions:

```bash
ss -tlnp | grep 8000
```

```
LISTEN 0      50                 *:8000            *:*    users:(("jwebserver",pid=1139,fd=5))
```

or `lsof -nP -i :8000`, which prints the PID and `5u` in the `FD` column (`u` means open for reading and writing). Your numbers will differ.

For the threads, use the PID:

```bash
ps -o nlwp= -p 1139            # 21
ls /proc/1139/task | wc -l     # the same number, one folder per thread
```

Confirm the socket in the fd table with `ls -l /proc/1139/fd`: fd 5 points to `socket:[...]`.

With `strace -f -p 1139 -e trace=accept,read,write,close` attached, the line you want is:

```
accept(5, {...}) = 8
```

The call runs on the listening fd 5 and returns 8, the new fd for this one client. Every later `read` and `write` for this request uses 8, not 5.
