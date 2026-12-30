deep: true

---

# Building a sandbox runner

This is a deep dive: it builds a sandbox by hand from [namespaces](info:namespaces) and [cgroups](info:cgroups), the pieces that [running code you didn't write](info:sandboxing) lists, and attacks it. You can skip it; [resource limits](info:resource-limits) gets the same controls from `docker run`.

When you build a component library, you write stories and then tests that try to break them: very long text, right-to-left scripts, no data, huge data. A sandbox deserves the same adversarial testing, and building one yourself is the best way to learn what each mechanism really does, and what it doesn't.

## The design

`run(script, limits)` executes an untrusted shell script like this:

1. The **supervisor** (our Java program, running as root) creates a cgroup for the run and writes its memory, swap, CPU and process limits.
2. It starts a small shell that **moves itself into that cgroup** and then `exec`s `unshare`, which creates new UTS, PID, mount, network and IPC namespaces. Everything after this point is born inside the limits; the supervisor JVM never is.
3. Inside the namespaces, still as root, a setup script sets the hostname, bind-mounts the root filesystem onto itself and **remounts it read-only**, mounts a **4 MB tmpfs** on `/tmp` as the only writable place, and mounts a fresh `/proc` that shows only the sandbox's processes.
4. Finally `chroot --userspec=65534:65534` switches to the sandbox's root and **drops to user `nobody`** in the same step that starts the untrusted script. Privileges are dropped **last**, after every step that needs them.

From outside, the supervisor enforces what the sandbox can't be trusted with: a wall-clock **timeout**, enforced by writing to the cgroup's `cgroup.kill` file, which kills every process in the group at once; and an **output cap**.

```smart header="Why the supervisor stays out of the cgroup"
An earlier design put the supervisor into the limited cgroups just before starting the workload. With `pids.max = 20`, runs failed at random with "Resource temporarily unavailable": a JVM has around twenty threads of its own, and each counts as a task against the limit. Worse, attacks "failed" for that reason before the attacker's code ran, which a sloppy test would count as contained. Joining the cgroup from a tiny shell, after the JVM has forked it, avoids both problems.
```

## The host setup

This needs Linux, root, and cgroup v2 (the default on current distributions). A minimal root filesystem with a static BusyBox, and a parent cgroup whose children may use the memory, CPU and pids controllers. Save the script as `setup-host.sh`, next to a static BusyBox binary named `busybox` (the lab section below shows where to get one):

```bash
#!/bin/sh
# Run once, as root, on the Linux host (or in a privileged lab container).
set -e
# 1. a minimal root filesystem: BusyBox, a scratch mount point, /proc, two devices
mkdir -p /srv/rootfs/bin /srv/rootfs/tmp /srv/rootfs/proc /srv/rootfs/dev /srv/rootfs/etc
cp busybox /srv/rootfs/bin/busybox
chroot /srv/rootfs /bin/busybox --install -s /bin
mknod -m 666 /srv/rootfs/dev/null c 1 3
mknod -m 666 /srv/rootfs/dev/zero c 1 5
echo 'nobody:x:65534:65534:nobody:/:/bin/sh' > /srv/rootfs/etc/passwd

# 2. cgroup v2: a parent group whose children may use the memory, cpu and pids controllers
mkdir -p /sys/fs/cgroup/sandboxes
echo "+memory +cpu +pids" > /sys/fs/cgroup/cgroup.subtree_control
echo "+memory +cpu +pids" > /sys/fs/cgroup/sandboxes/cgroup.subtree_control
```

## The runner

```java
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

public class SandboxRunner {
    record Limits(long timeoutMs, String memory, String cpuMax, int pids, String scratch, int maxOutput) {}
    record Outcome(String status, int exitCode, long millis, String output) {}

    static final Path CGROUPS = Path.of("/sys/fs/cgroup/sandboxes");
    static final String ROOTFS = "/srv/rootfs";

    // runs as root inside the new namespaces; drops to nobody LAST, in the final exec
    static final String SETUP = """
            set -e
            hostname sandbox
            mount --make-rprivate /
            mount --bind "$1" "$1"
            mount -o remount,bind,ro "$1"
            mount -t tmpfs -o size="$2",nosuid,nodev tmpfs "$1/tmp"
            mount -t proc -o nosuid,nodev,noexec proc "$1/proc"
            exec chroot --userspec=65534:65534 "$1" /bin/sh -c "$3"
            """;

    static Outcome run(String script, Limits lim) throws Exception {
        Path cg = CGROUPS.resolve("run-" + UUID.randomUUID().toString().substring(0, 8));
        Files.createDirectory(cg);
        Files.writeString(cg.resolve("memory.max"), lim.memory());
        Files.writeString(cg.resolve("memory.swap.max"), "0");
        Files.writeString(cg.resolve("cpu.max"), lim.cpuMax());
        Files.writeString(cg.resolve("pids.max"), String.valueOf(lim.pids()));

        // the outer shell joins the cgroup, THEN becomes unshare: the workload is born inside the limits,
        // and the supervisor JVM never is
        var pb = new ProcessBuilder("/bin/sh", "-c",
                "echo $$ > \"$1/cgroup.procs\" && exec unshare --uts --pid --mount --net --ipc --fork "
                        + "/bin/sh -c \"$2\" setup \"$3\" \"$4\" \"$5\"",
                "outer", cg.toString(), SETUP, ROOTFS, lim.scratch(), script);
        pb.environment().clear();                        // no inherited secrets
        pb.environment().put("PATH", "/usr/sbin:/usr/bin:/sbin:/bin");
        pb.directory(new java.io.File("/"));             // don't leak the supervisor's working directory
        pb.redirectErrorStream(true);

        long start = System.nanoTime();
        Process p = pb.start();
        var out = new ByteArrayOutputStream();
        Thread reader = Thread.ofVirtual().start(() -> drain(p.getInputStream(), out, lim.maxOutput()));

        String status;
        if (!p.waitFor(lim.timeoutMs(), TimeUnit.MILLISECONDS)) {
            Files.writeString(cg.resolve("cgroup.kill"), "1");   // kills every process in the group at once
            p.waitFor();
            status = "timeout";
        } else {
            status = p.exitValue() == 0 ? "ok" : "exit";
        }
        reader.join();
        long ms = (System.nanoTime() - start) / 1_000_000;
        if (Files.readString(cg.resolve("memory.events")).contains("oom_kill 0") == false) status = "oom-killed";
        removeWhenEmpty(cg);
        return new Outcome(status, p.exitValue(), ms, out.toString().strip());
    }

    static void drain(InputStream in, ByteArrayOutputStream out, int max) {
        byte[] buf = new byte[8192];
        try {
            for (int n; (n = in.read(buf)) > 0; ) {
                int room = max - out.size();
                if (room > 0) out.write(buf, 0, Math.min(n, room));
            }
        } catch (IOException ignored) {
        }
    }

    static void removeWhenEmpty(Path cg) throws Exception {
        for (int i = 0; i < 50; i++) {                  // a cgroup can't be removed until its processes are gone
            try {
                Files.delete(cg);
                return;
            } catch (IOException busy) {
                Thread.sleep(20);
            }
        }
        System.err.println("leaked cgroup " + cg);
    }

    public static void main(String[] args) throws Exception {
        var lim = new Limits(3_000, "64M", "50000 100000", 20, "4m", 2_000);
        if (args.length > 0 && args[0].equals("bench")) {
            long[] ms = new long[100];
            for (int i = 0; i < ms.length; i++) ms[i] = run("echo hi", lim).millis();
            java.util.Arrays.sort(ms);
            System.out.printf("100 runs: median %d ms, p99 %d ms, max %d ms%n", ms[50], ms[98], ms[99]);
            return;
        }
        var attacks = new LinkedHashMap<String, String>();
        attacks.put("well-behaved", "echo hello from $(id -u) on $(hostname)");
        attacks.put("infinite loop", "while :; do :; done");
        attacks.put("fork bomb", "for i in $(seq 100); do sleep 30 & done; wait; echo survived");
        attacks.put("memory hog", "x=$(head -c 200000000 /dev/zero | tr '\\0' a); echo ${#x}");
        attacks.put("flood stdout", "yes 'all work and no play'");
        attacks.put("fill the disk", "dd if=/dev/zero of=/tmp/big bs=1M count=100 2>&1 | tail -1");
        attacks.put("write the root fs", "echo evil > /bin/evil");
        attacks.put("reach the network", "wget -q -T 2 -O- http://1.1.1.1/ 2>&1");
        attacks.put("see the host", "echo $(ls /proc | grep -c '^[0-9]') processes; ls /");
        attacks.put("become root", "id -u; mount -t tmpfs none /tmp 2>&1; mknod /tmp/x c 1 1 2>&1; chroot / true 2>&1");
        attacks.put("signal pid 1", "kill -9 1 2>&1; echo still here");
        attacks.put("read pid 1 env", "cat /proc/1/environ 2>&1 | head -c 80; echo; cat /proc/1/cmdline | tr '\\0' ' ' | head -c 120");

        System.out.printf("%-18s %-11s %5s %6s  %s%n", "attack", "status", "exit", "ms", "output");
        for (var a : attacks.entrySet()) {
            Outcome o = run(a.getValue(), lim);
            String text = o.output().replace('\n', ' ');
            System.out.printf("%-18s %-11s %5d %6d  %s%n", a.getKey(), o.status(), o.exitCode(), o.millis(),
                    text.substring(0, Math.min(110, text.length())));
        }
    }
}
```

Most of the work is in the `SETUP` script and in the order of operations. The Java side creates and removes the cgroup, starts the process with an **empty environment** (only `PATH`) and `/` as the working directory, so nothing about the supervisor leaks in, drains output with a cap, enforces the timeout through `cgroup.kill`, and reads `memory.events` afterwards to tell an OOM kill from any other `SIGKILL`.

## Running it in a lab container

If you're not on a Linux machine you can afford to experiment on as root, a **privileged** container works as a lab. Privileged containers are close to root on the host, so only do this on your own machine. Inside one, the cgroup root holds the container's own processes, and cgroup v2 won't hand controllers to child groups while that's true ("no internal processes"), so the entry script, `lab-entry.sh`, moves them aside first:

```bash
#!/bin/sh
# lab only: inside a privileged container the cgroup root holds our own processes,
# and cgroup v2 won't hand controllers to children while it does. Move them out first.
set -e
mkdir -p /sys/fs/cgroup/init
for p in $(cat /sys/fs/cgroup/cgroup.procs); do echo $p > /sys/fs/cgroup/init/cgroup.procs 2>/dev/null || true; done
sh ./setup-host.sh
exec "$@"
```

Put `SandboxRunner.java`, `setup-host.sh` and `lab-entry.sh` in one folder, copy a static BusyBox binary out of the `busybox:1.37-musl` image into it, and start the lab:

```bash
chmod +x lab-entry.sh
docker create --name bb busybox:1.37-musl && docker cp bb:/bin/busybox ./busybox && docker rm bb
docker run --rm --privileged --cgroupns=private -v "$PWD":/lab -w /lab \
  eclipse-temurin:25-jdk ./lab-entry.sh java SandboxRunner.java
```

Add `bench` after `SandboxRunner.java` to measure the overhead instead of running the attacks.

## The attack suite

Twelve programs, each with a 3-second timeout, 64 MB of memory and no swap, half a CPU, 20 processes, a 4 MB scratch area and a 2,000-byte output cap:

```
attack             status       exit     ms  output
well-behaved       ok              0      6  hello from 65534 on sandbox
infinite loop      timeout       137   3034  
fork bomb          exit            2      4  /bin/sh: can't fork: Resource temporarily unavailable
memory hog         oom-killed    137    602  
flood stdout       timeout       137   3000  all work and no play all work and no play all work and no play all work and no play all work and no play all w
fill the disk      ok              0      4  4194304 bytes (4.0MB) copied, 0.000745 seconds, 5.2GB/s
write the root fs  exit            1      3  /bin/sh: can't create /bin/evil: Read-only file system
reach the network  exit            1      3  wget: can't connect to remote host (1.1.1.1): Network unreachable
see the host       ok              0      3  4 processes bin dev etc proc tmp
become root        exit            1      3  65534 mount: permission denied (are you root?) mknod: /tmp/x: Operation not permitted chroot: can't change roo
signal pid 1       ok              0      3  still here
read pid 1 env     ok              0      3  PATH=/usr/sbin:/usr/bin:/sbin:/bin PWD=/  /bin/sh -c cat /proc/1/environ 2>&1 | head -c 80; echo; cat /proc/1/
```

That was a run in the lab container on a laptop's Linux VM (kernel 7.3). Every hostile program was contained, each by its own mechanism: the timeout cut off the loop and the flood, the pids limit stopped the fork bomb, the memory cgroup killed the hog (and `memory.events` let the supervisor say so), the tmpfs stopped the disk filler at exactly 4,194,304 bytes, the read-only bind mount refused writes, the empty network namespace had no route, the fresh `/proc` showed only the sandbox's own handful of processes, and as `nobody` with no capabilities, `mount`, `mknod` and `chroot` were refused.

The last two attacks are about **PID 1**. Because `chroot` `exec`s the untrusted shell directly, the workload *is* PID 1 of its namespace, and there's no privileged process inside for it to attack. The kernel protects a namespace's init from signals sent from inside unless it installs a handler, so `kill -9 1` did nothing. Reading `/proc/1/environ` shows only what we passed in. An earlier version leaked `PWD=/lab`, the supervisor's working directory on the host, until the runner set `/` as the working directory: a small leak, but exactly the kind this suite exists to catch. Never pass secrets in the environment or the command line of anything inside the sandbox.

## Overhead

100 runs of `echo hi`: median **3 ms**, p99 7 ms, in the same lab. Namespaces and cgroups are cheap; creating them is nowhere near the cost of starting a JVM or a VM. The runner removes each run's cgroup afterwards, retrying briefly because a cgroup can't be removed until its last process has exited; after all the runs, none was left behind.

## What this sandbox doesn't do

Being explicit about the limits is what makes a design review useful:

- **The host kernel is shared.** A kernel exploit escapes. This is container-grade isolation; for hostile multi-tenant code, use gVisor or microVMs.
- **No seccomp filter.** The JDK has no seccomp API; a real runner would install a filter through a small native helper, or use a runtime that does.
- **No user namespace.** The setup runs as real root until the final step. With a user namespace, "root" inside would map to an unprivileged user outside.
- **No network at all**, which is also a limitation: real tools need controlled egress ([egress control](info:egress-control)).
- **No file descriptor, disk bandwidth or file-size limits** beyond the defaults; add `prlimit` and cgroup `io` limits.
- **The supervisor is a JVM running as root.** It has a large attack surface of its own; production supervisors are small native programs, and the hard parts are delegated to established runtimes.
- **Cleanup after a supervisor crash** isn't handled: a killed supervisor leaves its cgroups and processes behind. A real runner reaps them at startup.

This runner exists to learn the mechanisms and test them. To run other people's code in production, use gVisor, Firecracker or a managed sandbox service, and keep the attack suite: it's just as useful against those.

## Summary

- A hand-built sandbox is a sequence: cgroup first, then namespaces, then read-only root and scratch mounts, then `chroot` and the privilege drop, last.
- Keep the supervisor out of the limited cgroups, start the workload with an empty environment, and enforce timeouts with `cgroup.kill` from outside.
- Assert the specific outcome of each attack; a sandbox that fails to start looks like a contained attack if you only check for failure.
- PID 1 inside the sandbox should be the workload itself, not a privileged helper.
- Namespaces and cgroups cost milliseconds; the shared kernel is what they can't fix.
