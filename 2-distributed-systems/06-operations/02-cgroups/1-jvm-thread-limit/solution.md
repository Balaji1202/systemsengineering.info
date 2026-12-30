The JVM doesn't even start:

```bash
echo 15 > /sys/fs/cgroup/orders/pids.max
run java Spin
```

```
[0.020s][warning][os,thread] Failed to start thread "Unknown thread" - pthread_create failed (EAGAIN) for attributes: stacksize: 2040k, guardsize: 0k, detached.
Error occurred during initialization of VM
java.lang.OutOfMemoryError: unable to create native thread: possibly out of memory or process/resource limits reached
```

The error says `OutOfMemoryError`, but memory has nothing to do with it: `pthread_create` failed with `EAGAIN`, because the group hit its pids limit.

To count the threads, raise the limit, start the program in the background and read its status file:

```bash
echo 100 > /sys/fs/cgroup/orders/pids.max
run sh -c 'java Spin & sleep 1; grep Threads /proc/$!/status; wait'
```

```
Threads:	18
```

An idle single-threaded program already has 18 threads in a typical run: garbage collector workers, JIT compiler threads, the reference handler, the signal dispatcher and more. The exact number depends on the JDK version, the garbage collector and the CPU count the JVM sees.

The lesson for real limits: a pids limit that a small native binary passes easily can stop a JVM at startup. Set it from a measured thread count under load (every thread pool and every platform thread counts), plus headroom. Virtual threads don't count, because they aren't OS threads; their carrier threads do.
