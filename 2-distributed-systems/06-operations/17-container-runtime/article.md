deep: true

---

# Build a tiny container runtime in Java

This is a deep dive: it builds a working container runtime on top of [namespaces](info:namespaces) and [cgroups](info:cgroups), in about 120 lines of Java. You can skip it; nothing later depends on it.

Building a miniature of a tool you use every day is the fastest way to stop being afraid of it. Here we write a toy `docker run`: a program that starts a process with its own hostname, process tree, network stack and filesystem, under memory, CPU and process limits, and then watches the kernel enforce them.

There's a twist. Production runtimes such as `runc` and `crun` are written in Go and C, and for good reason. A JVM is an awkward thing to put at a kernel boundary: it loads classes lazily from its installation directory, it runs a dozen threads before your `main`, and its standard library has no way to create namespaces. Each of those shows up as a real bug below, and each teaches something about running a JVM in containers.

## The design

`Mini run <rootfs> <command...>` works in two steps, like the real runtimes:

1. **The parent** creates a cgroup and writes the requested limits into it. Then it starts a *new copy of itself*, in `child` mode, inside new UTS, PID, mount and network namespaces.
2. **The child**, now PID 1 of a fresh PID namespace, sets the hostname, makes its mounts private, changes its root directory to `<rootfs>`, mounts `/proc`, starts the workload inside the cgroup, waits for it, and exits with the workload's exit code.

Why start a new process instead of entering namespaces in place? A PID namespace applies only to processes created *after* it, so the container's first process must be a new one ([Namespaces](info:namespaces) showed the same `--fork` rule). And a JVM can't move all its threads into new namespaces safely anyway.

## What Java can and can't do here

The JDK's `ProcessBuilder` starts processes, but it has no option for namespace flags (the `clone` flags that Go exposes as `SysProcAttr.Cloneflags`), and there are no Java methods for `sethostname`, `mount` or `chroot`. Two honest options remain:

- **Shell out** to the Linux `unshare` tool to create the namespaces. We do this for the parent step.
- **Call the C library directly** with the **Foreign Function & Memory API** (`java.lang.foreign`, final since Java 22). We do this for the system calls the child needs. Before FFM, the only way was JNI, which means writing and compiling C.

Here's how a C function becomes a Java method handle:

```java
static final Linker LINKER = Linker.nativeLinker();

static final MethodHandle SETHOSTNAME = LINKER.downcallHandle(
        LINKER.defaultLookup().find("sethostname").orElseThrow(),
        FunctionDescriptor.of(JAVA_INT, ADDRESS, JAVA_LONG));     // int sethostname(const char*, size_t)

try (Arena arena = Arena.ofConfined()) {
    String name = "container";
    int rc = (int) SETHOSTNAME.invokeExact(arena.allocateFrom(name), (long) name.length());
}
```

`defaultLookup()` finds symbols in the C library. The `FunctionDescriptor` spells out the C signature in Java types: `JAVA_INT` for `int`, `ADDRESS` for a pointer, `JAVA_LONG` for `size_t` on 64-bit Linux. `arena.allocateFrom(name)` copies the string into native memory as a NUL-terminated C string, and the `Arena` frees it when the `try` block ends. `invokeExact` needs the exact types, which is why the length is cast to `long` and the result to `int`.

Calling native code is a "restricted" operation, so run the program with `--enable-native-access=ALL-UNNAMED`, or the JVM prints a warning (and future versions may refuse).

## A root filesystem and a lab

You need Linux and root. On a Mac, use a throwaway privileged container, as in [cgroups](info:cgroups):

```bash
docker run --rm -it --privileged --name runtime-lab -v "$PWD":/work eclipse-temurin:25-jdk bash
```

A container needs a filesystem to live in. An image's layers, unpacked, are just a directory tree ([Container images](info:container-images)), so for a toy we build one by hand with BusyBox, a single static binary that acts as dozens of commands:

```bash
apt-get update && apt-get install -y busybox-static
mkdir -p /tmp/rootfs/bin /tmp/rootfs/proc /tmp/rootfs/etc /tmp/rootfs/tmp /tmp/rootfs/dev
cp /bin/busybox /tmp/rootfs/bin/busybox
for c in sh ls ps hostname cat echo head tr sleep id wc ip time; do ln -s busybox /tmp/rootfs/bin/$c; done
mknod -m 666 /tmp/rootfs/dev/null c 1 3
mknod -m 666 /tmp/rootfs/dev/zero c 1 5
echo "from inside the container image" > /tmp/rootfs/etc/motd
```

Then prepare the cgroup tree as in the cgroups article, so that child groups can use the memory, CPU and pids controllers:

```bash
cd /sys/fs/cgroup
mkdir init
for pid in $(cat cgroup.procs); do echo $pid > init/cgroup.procs; done 2>/dev/null
echo "+memory +cpu +pids" > cgroup.subtree_control
cd /work
```

## The code

Save this as `Mini.java` in the folder you started the lab from, so it appears in `/work`:

```java
import java.io.FileOutputStream;
import java.lang.foreign.Arena;
import java.lang.foreign.FunctionDescriptor;
import java.lang.foreign.Linker;
import java.lang.foreign.MemoryLayout;
import java.lang.foreign.MemorySegment;
import java.lang.invoke.MethodHandle;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

import static java.lang.foreign.ValueLayout.ADDRESS;
import static java.lang.foreign.ValueLayout.JAVA_INT;
import static java.lang.foreign.ValueLayout.JAVA_LONG;

public class Mini {
    // ---- a tiny libc binding with the Foreign Function & Memory API ----
    static final Linker LINKER = Linker.nativeLinker();
    static final MethodHandle SETHOSTNAME = libc("sethostname", JAVA_INT, ADDRESS, JAVA_LONG);
    static final MethodHandle MOUNT = libc("mount", JAVA_INT, ADDRESS, ADDRESS, ADDRESS, JAVA_LONG, ADDRESS);
    static final MethodHandle UMOUNT2 = libc("umount2", JAVA_INT, ADDRESS, JAVA_INT);
    static final MethodHandle CHROOT = libc("chroot", JAVA_INT, ADDRESS);
    static final MethodHandle CHDIR = libc("chdir", JAVA_INT, ADDRESS);

    static final long MS_REC = 16384, MS_PRIVATE = 1 << 18;
    static final String CGROUP = "/sys/fs/cgroup/mini";

    static MethodHandle libc(String name, MemoryLayout ret, MemoryLayout... args) {
        var fn = LINKER.defaultLookup().find(name).orElseThrow();
        return LINKER.downcallHandle(fn, FunctionDescriptor.of(ret, args));
    }

    static void check(String what, int rc) {
        if (rc != 0) throw new IllegalStateException(what + " failed (rc=" + rc + ")");
    }

    public static void main(String[] args) throws Throwable {
        switch (args[0]) {
            case "run" -> run(Arrays.copyOfRange(args, 1, args.length));
            case "child" -> child(args[1], Arrays.copyOfRange(args, 2, args.length));
            default -> throw new IllegalArgumentException("usage: Mini run <rootfs> <command...>");
        }
    }

    // ---- parent: set up the cgroup, then start a copy of ourselves in new namespaces ----
    static void run(String[] args) throws Exception {
        setUpCgroup();
        List<String> cmd = new ArrayList<>(List.of(
                "unshare", "--uts", "--pid", "--mount", "--net", "--fork",
                ProcessHandle.current().info().command().orElseThrow(),
                "--enable-native-access=ALL-UNNAMED",
                "-Djdk.lang.Process.launchMechanism=FORK",
                "-cp", System.getProperty("java.class.path"),
                "Mini", "child"));
        cmd.addAll(List.of(args));
        int rc = new ProcessBuilder(cmd).inheritIO().start().waitFor();
        System.out.println("container exited with " + rc);
        System.exit(rc);
    }

    static void setUpCgroup() throws Exception {
        Path dir = Path.of(CGROUP);
        Files.createDirectories(dir);
        String mem = System.getenv("MEM_MB"), cpu = System.getenv("CPU_PCT"), pids = System.getenv("PIDS_MAX");
        Files.writeString(dir.resolve("memory.max"), isSet(mem) ? Long.parseLong(mem) * 1024 * 1024 + "" : "max");
        Files.writeString(dir.resolve("memory.swap.max"), "0");
        Files.writeString(dir.resolve("cpu.max"), isSet(cpu) ? Integer.parseInt(cpu) * 1000 + " 100000" : "max 100000");
        Files.writeString(dir.resolve("pids.max"), isSet(pids) ? pids : "max");
    }

    static boolean isSet(String v) {
        return v != null && !v.isBlank();
    }

    // ---- child: runs as PID 1 inside the new namespaces ----
    static void child(String rootfs, String[] command) throws Throwable {
        try (Arena arena = Arena.ofConfined()) {
            String hostname = "container";
            check("sethostname", (int) SETHOSTNAME.invokeExact(arena.allocateFrom(hostname), (long) hostname.length()));
            check("make mounts private", (int) MOUNT.invokeExact(MemorySegment.NULL, arena.allocateFrom("/"),
                    MemorySegment.NULL, MS_REC | MS_PRIVATE, MemorySegment.NULL));

            // Open both cgroup.procs files now: an open file survives the chroot.
            String myCgroup = Files.readString(Path.of("/proc/self/cgroup")).strip().substring(3);
            var join = new FileOutputStream(CGROUP + "/cgroup.procs");
            var leave = new FileOutputStream("/sys/fs/cgroup" + myCgroup + "/cgroup.procs");

            // Warm up: load every class that starting and waiting for a process needs.
            new ProcessBuilder("/bin/true").start().waitFor();

            check("chroot", (int) CHROOT.invokeExact(arena.allocateFrom(rootfs)));
            check("chdir", (int) CHDIR.invokeExact(arena.allocateFrom("/")));
            check("mount /proc", (int) MOUNT.invokeExact(arena.allocateFrom("proc"), arena.allocateFrom("/proc"),
                    arena.allocateFrom("proc"), 0L, MemorySegment.NULL));

            join.write("0".getBytes());                 // 0 means "the calling process"
            Process workload = new ProcessBuilder(command).inheritIO().start();
            leave.write("0".getBytes());                // the supervisor steps out again
            int rc = workload.waitFor();

            int ignored = (int) UMOUNT2.invokeExact(arena.allocateFrom("/proc"), 0);
            Runtime.getRuntime().halt(rc);              // exit() would load more classes
        }
    }
}
```

A few details worth pointing out:

- The parent reuses its own `java` executable (`ProcessHandle.current().info().command()`) and class path, so the child runs the same code.
- `MS_REC | MS_PRIVATE` on `/` stops mount events from spreading between the container and the host. Without it, mounting `/proc` inside the container can show up on the host.
- Writing `"0"` to a `cgroup.procs` file means "move the process that's writing". In a PID namespace, the supervisor's host PID isn't even visible to it, so `0` is the simplest way to name itself.
- The cgroup limits come from environment variables: `MEM_MB`, `CPU_PCT` and `PIDS_MAX`.

## Isolation

Compile it and run a shell command inside a container:

```bash
javac -d /tmp/out Mini.java
java --enable-native-access=ALL-UNNAMED -cp /tmp/out Mini run /tmp/rootfs \
  /bin/sh -c 'echo "hostname: $(hostname)"; ps; ls /; cat /etc/motd; ip addr'
```

```
hostname: container
PID   USER     COMMAND
    1 0        /opt/java/openjdk/bin/java --enable-native-access=ALL-UNNAMED -Djdk.lang.Process.launchMechanism=FORK -cp /tmp/out Mini child /tmp/rootfs /bin/sh -c ...
   24 0        /bin/sh -c echo "hostname: $(hostname)"; ps; ls /; cat /etc/motd; ip addr
   26 0        {ps} /bin/sh -c echo "hostname: $(hostname)"; ps; ls /; cat /etc/motd; ip addr
bin
dev
etc
proc
tmp
from inside the container image
1: lo: <LOOPBACK> mtu 65536 qdisc noop qlen 1000
    link/loopback 00:00:00:00:00:00 brd 00:00:00:00:00:00
container exited with 0
```

(The first command line is shortened.) Everything from the namespaces article is here: its own hostname, its own process list with the Java supervisor as PID 1, the BusyBox directory as `/`, and a network namespace with only a loopback interface. Running `hostname` on the host afterwards shows its name is unchanged.

The PIDs jump from 1 to 24 because the supervisor's own JVM threads and its warm-up process used the numbers in between. In Linux, threads take IDs from the same space as processes.

## Three problems that only happen on a JVM

### After chroot, the JVM can't find itself

The `/bin/true` warm-up looks pointless. Remove it and run `/bin/echo hello`: the workload still runs, but the supervisor fails:

```
hello
Exception in thread "main" java.lang.UnsatisfiedLinkError: no jimage in system library path: /opt/java/openjdk/lib
container exited with 1
```

The JVM loads classes **lazily**, from files in its installation directory (`lib/modules`, read through the native `jimage` library). After `chroot`, that directory is invisible. The first time the supervisor needs a class it hasn't loaded yet, here the code that waits for a process to exit, loading fails. Running one throwaway process before the `chroot` loads every class on that path while the files are still visible. For the same reason the child exits with `Runtime.halt()`: `System.exit()` runs shutdown machinery that loads more classes.

### The default way of starting processes needs a helper binary

Remove the `-Djdk.lang.Process.launchMechanism=FORK` option, and starting the workload fails:

```
Exception in thread "main" java.io.IOException: Cannot run program "/bin/echo": posix_spawn failed, error: 2 (No such file or directory)
```

On Linux, the JDK starts processes by default with `posix_spawn` of a small helper program, `jspawnhelper`, from the JDK's `lib` directory, which, again, isn't there after the `chroot`. The `FORK` mechanism forks the JVM directly and needs no helper.

### The OOM killer can choose the supervisor

The child joins the cgroup only to start the workload, then immediately leaves. Why not simply put the supervisor in the cgroup and let the workload inherit it? Try it: delete the `leave.write(...)` line and run a workload that builds a 200 MB string under a 50 MB limit:

```bash
MEM_MB=50 java --enable-native-access=ALL-UNNAMED -cp /tmp/out Mini run /tmp/rootfs \
  /bin/sh -c 'x=$(head -c 200000000 /dev/zero | tr "\0" a); echo finished: ${#x} bytes'
```

In four out of four runs, the kernel log (`dmesg`) named the victim:

```
Memory cgroup out of memory: Killed process 104742 (java) total-vm:5971788kB, anon-rss:66744kB, ...
```

The OOM killer picks the process using the most memory in the group, and an idle JVM supervisor (about 67 MB here) is bigger than a shell that's still growing its string. Killing PID 1 of a PID namespace kills everything in it, so the whole container vanished with exit code 137 and no explanation. The rule real runtimes follow: **the supervisor must not live under the workload's limits.**

## Limits

With the join-and-leave version, run the same memory test once without a limit and three times with `MEM_MB=50`:

```
no limit:   finished: 200000000 bytes      container exited with 0
MEM_MB=50:  container exited with 137      (3 of 3 runs; memory.events shows oom_kill 3)
```

This time the workload is the only process in the group, so it's the one killed: you've reproduced `docker run --memory=50m`.

**CPU.** BusyBox's `time` measures a shell loop of a million iterations under different quotas:

```bash
CPU_PCT=25 java --enable-native-access=ALL-UNNAMED -cp /tmp/out Mini run /tmp/rootfs \
  /bin/sh -c 'time sh -c "i=0; while [ \$i -lt 1000000 ]; do i=\$((i+1)); done"'
```

`real` is the wall time and `user` the CPU time. A typical run, for no `CPU_PCT` and then 50, 25 and 10:

| `CPU_PCT` | Wall time | CPU time | Slowdown |
|---|---|---|---|
| none | 1.49 s | 1.43 s | 1.0x |
| 50 | 2.98 s | 1.49 s | 2.0x |
| 25 | 5.56 s | 1.41 s | 3.7x |
| 10 | 13.04 s | 1.31 s | 8.8x |

The CPU time barely changes; the wall time grows as the quota shrinks. The loop is throttled, not slowed.

**Processes.** With `PIDS_MAX=40`, a fork loop (`/bin/sh -c 'i=0; while [ $i -lt 100 ]; do sleep 5 & i=$((i+1)); done'`) stopped after 39 background processes with `/bin/sh: can't fork: Resource temporarily unavailable`: the shell plus 39 children is 40.

But try a small limit, and the workload can't even start:

```bash
PIDS_MAX=19 java --enable-native-access=ALL-UNNAMED -cp /tmp/out Mini run /tmp/rootfs /bin/echo started
```

```
Exception in thread "main" java.io.IOException: Cannot run program "/bin/echo": fork failed, error: 11 (Resource temporarily unavailable)
```

`PIDS_MAX=20` works. Writing to `cgroup.procs` moves the *whole* supervisor process, all its threads, into the group, and the pids controller counts threads. For the instant between joining and leaving, the JVM's own threads fill the group, and the `fork` for the workload is refused. A small native supervisor with one thread doesn't have this problem, which is one more reason real runtimes aren't JVMs. (Real runtimes also avoid the join-and-leave dance entirely: Linux's `clone3` system call can create a process directly inside a target cgroup.)

## What the toy leaves out

Real runtimes do much more:

- **Layered images** on an overlay filesystem, instead of one directory.
- **Networking**: a veth pair and a bridge, so the container can reach the world and be reached.
- **User namespaces**, so root in the container isn't root on the host, plus dropped **capabilities**, a **seccomp** filter that blocks dangerous system calls, and AppArmor or SELinux profiles. [Sandboxing](info:sandboxing) covers these.
- **`pivot_root`** instead of `chroot`. A process with enough privileges can escape a `chroot`; `pivot_root` swaps the root of the whole mount namespace and lets the old root be unmounted.
- **Lifecycle**: signal forwarding, stopping, restarting, logs, health checks.

```warn header="This is not a security boundary"
The toy runs as root, keeps every capability, and uses `chroot`. A process inside it can escape. It's for learning how containers work, never for running code you don't trust.
```

Reading `runc`'s source afterwards is worth an evening: you'll recognize every step.

## Summary

- A container runtime is a supervisor that starts a process in new namespaces, under cgroup limits, with a changed root, and then waits for it.
- Java has no API for namespaces or mounts: shell out to `unshare`, and call `sethostname`, `mount`, `chroot` and `chdir` through the Foreign Function & Memory API.
- After `chroot`, a JVM can't load classes or helper binaries from its installation: warm up first, use the `FORK` launch mechanism, and exit with `halt`.
- The supervisor must not live under the workload's memory limit, or the OOM killer may pick it and take the container down.
- The pids controller counts threads, so a JVM's own threads matter whenever it's in a limited group.
- Memory limits kill (exit 137), CPU quotas throttle, and pids limits stop forks: the same behavior Docker and Kubernetes give you, because they use the same files.
