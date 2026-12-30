Set them in the last root step, so they apply to everything the untrusted script starts. `prlimit` (from util-linux) runs a command with the given limits; setting soft and hard limits to the same value means `nobody` can't raise them:

```java
static final String SETUP = """
        set -e
        hostname sandbox
        mount --make-rprivate /
        mount --bind "$1" "$1"
        mount -o remount,bind,ro "$1"
        mount -t tmpfs -o size="$2",nosuid,nodev tmpfs "$1/tmp"
        mount -t proc -o nosuid,nodev,noexec proc "$1/proc"
        exec prlimit --nofile=256:256 --fsize=1048576:1048576 \\
            chroot --userspec=65534:65534 "$1" /bin/sh -c "$3"
        """;
```

The attacks:

```java
attacks.put("open many files", "ulimit -n; for i in $(seq 10 400); do eval \"exec $i</dev/null\" 2>/dev/null || { echo stopped at fd $i; break; }; done");
attacks.put("one big file", "dd if=/dev/zero of=/tmp/big bs=1M count=3 2>&1 | tail -1");
attacks.put("sparse 1 GB file", "dd if=/dev/zero of=/tmp/sparse bs=1 count=1 seek=1073741823 2>&1 | tail -1");
```

```
attack             status       exit     ms  output
open many files    exit            1      5  256
one big file       ok              0      3  File size limit exceeded
sparse 1 GB file   ok              0      2  File size limit exceeded
```

- `ulimit -n` reports 256 inside the sandbox. BusyBox `sh` treats a failed `exec` redirection as fatal and exits with status 1 before reaching the `echo`; a test should assert on the reported limit and the failure, not on that message.
- Both `dd` runs were killed by `SIGXFSZ` when they crossed 1 MB. The sparse file would have used almost no disk, but its *size* is what `RLIMIT_FSIZE` limits, so seeking past 1 MB fails too. The runs report `ok` because the pipeline's status is that of `tail`; to classify correctly, check `dd`'s own status rather than the pipeline's, or look at the file afterwards.

Without these limits, the tmpfs size still caps how much disk the sandbox uses; the file-size limit fails earlier and with a clear signal, and the descriptor limit protects the kernel's per-process tables.
