Two changes in `child`. First, the warm-up exercises the same `Process` methods the new code uses, while the JDK's files are still visible:

```java
String timeout = System.getenv("TIMEOUT_S");
Process warmUp = new ProcessBuilder("/bin/true").start();
warmUp.waitFor(10, TimeUnit.SECONDS);
warmUp.destroyForcibly();
```

Second, the wait (add `import java.util.concurrent.TimeUnit;`):

```java
int rc;
if (isSet(timeout) && !workload.waitFor(Long.parseLong(timeout), TimeUnit.SECONDS)) {
    System.err.println("workload exceeded " + timeout + " s, killing it");
    workload.destroyForcibly();
    rc = workload.waitFor();
} else {
    rc = workload.waitFor();
}
```

```bash
TIMEOUT_S=2 java --enable-native-access=ALL-UNNAMED -cp /tmp/out Mini run /tmp/rootfs \
  /bin/sh -c 'echo working; sleep 30; echo never'
```

```
working
workload exceeded 2 s, killing it
container exited with 137
```

`destroyForcibly()` sends `SIGKILL`, and Java reports a process killed by signal 9 as exit code 128 + 9 = 137, the same code an OOM kill produces. Killing the shell leaves its child `sleep` orphaned, but not for long: when the supervisor (PID 1) exits right after, the kernel kills every remaining process in the PID namespace. That's PID 1's special role working in our favor.

In a typical run, the timeout path also worked with only the original warm-up, because `waitFor(long, TimeUnit)` and `destroyForcibly()` happened to need no new classes from disk. Don't rely on that: which classes load lazily differs between JDK versions. Warming up exactly the methods you'll call after the `chroot` is the robust habit.
