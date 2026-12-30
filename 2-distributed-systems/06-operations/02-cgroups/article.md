# cgroups: what a process can use

Four services share one machine. One of them has a memory leak, and at 9 a.m. it has grown to fill all the RAM. The kernel starts killing processes, and the other three services go down with it. On a shared machine, one runaway process can take down everything else, unless the kernel enforces limits.

[Namespaces](info:namespaces) decide what a process can **see**. **Control groups**, or **cgroups**, decide how much it can **use**: memory, CPU time, number of processes, disk bandwidth. Every `docker run --memory=512m` and every Kubernetes `resources.limits` ends up as a cgroup setting. Here you set those limits by hand, push a JVM past them, and watch what the kernel does.

## A cgroup is a directory

A cgroup is a group of processes that share limits and accounting. The interface is the filesystem: a cgroup is a **directory** under `/sys/fs/cgroup`, its settings are **files** in that directory, and you put a process in it by writing the process's PID into its `cgroup.procs` file.

The main **controllers** (the kinds of resource a cgroup can limit) are:

- **memory**: a maximum amount of RAM. A group that exceeds it has a process killed by the kernel's **OOM killer** ("out of memory").
- **cpu**: a relative weight, or a hard **quota** such as "25 ms of CPU time per 100 ms". A group that uses its quota is **throttled**: paused until the next period.
- **pids**: a maximum number of processes and threads, which defends against fork bombs.
- **io**: limits on disk bandwidth.

All current Linux distributions use **cgroup v2**, a single tree where each directory can use every controller. Older material (and the source of many blog posts) uses cgroup v1, with a separate tree per controller and different file names such as `memory.limit_in_bytes`. We use v2 throughout.

## A lab with a writable cgroup tree

You need a Linux shell where you may write to `/sys/fs/cgroup`. In a throwaway Docker container that means `--privileged`, which gives the container its own writable cgroup subtree:

```bash
docker run --rm -it --privileged --name cgroup-lab -v "$PWD":/lab eclipse-temurin:25-jdk bash
```

As in the namespaces lab, `-v "$PWD":/lab` shares your current folder with the container, so Java files you save there with your editor show up in `/lab`.

```warn header="A lab, not a pattern"
`--privileged` turns off almost every protection Docker applies. It's acceptable for a container you'll throw away in ten minutes on your own laptop, and for nothing else.
```

Inside, the container's cgroup is the root of the tree you see. cgroup v2 has one rule to work around first: a cgroup that has processes of its own can't hand controllers down to child groups. So we move the shell into a child group called `init`, then enable the three controllers for children:

```bash
cd /sys/fs/cgroup
mkdir init
for pid in $(cat cgroup.procs); do echo $pid > init/cgroup.procs; done 2>/dev/null
echo "+memory +cpu +pids" > cgroup.subtree_control
```

Now create a group for our "orders service" and give it a 128 MB memory limit, with swap disabled so the limit is real:

```bash
mkdir orders
echo 128M > orders/memory.max
echo 0 > orders/memory.swap.max
cat orders/memory.max
```

```
134217728
```

To run a command inside the group, a small helper: a shell writes its own PID into `cgroup.procs`, then replaces itself with the command, which inherits the group:

```bash
run() { sh -c 'echo $$ > /sys/fs/cgroup/orders/cgroup.procs; exec "$@"' sh "$@"; }
```

A child process is always born in its parent's cgroup. Container runtimes rely on the same rule.

## Memory: the limit kills

This program allocates memory in 10 MB blocks and writes to every 4 KB page of each block. Writing matters: Linux hands out real memory only when a page is first touched.

```java
import java.util.ArrayList;
import java.util.List;

public class Hog {
    public static void main(String[] args) {
        List<byte[]> blocks = new ArrayList<>();
        for (int mb = 10; mb <= 500; mb += 10) {
            byte[] block = new byte[10 * 1024 * 1024];
            for (int i = 0; i < block.length; i += 4096) {
                block[i] = 1;                       // touch every page so it is really used
            }
            blocks.add(block);
            System.out.println("allocated " + mb + " MB");
        }
    }
}
```

Save it in the shared folder, go back there with `cd /lab`, and compile it with `javac -d . Hog.java`. Then run it in the group with a heap that's allowed to grow far past the cgroup limit:

```bash
run java -Xmx1g Hog | tail -2; echo "exit status: ${PIPESTATUS[0]}"
```

```
allocated 70 MB
allocated 80 MB
exit status: 137
```

The JVM got to 80 MB of data (plus its own overhead) and vanished. No `OutOfMemoryError`, no stack trace, no shutdown hook: the kernel sent `SIGKILL`, which a process can't catch. The exit status 137 is 128 + 9, "killed by signal 9". The group's event counter confirms who did it:

```bash
grep oom_kill /sys/fs/cgroup/orders/memory.events
```

```
oom_kill 1
```

In three runs on a laptop, all three ended the same way. When Docker shows `OOMKilled` or Kubernetes shows `Reason: OOMKilled, Exit Code: 137`, this is the event behind it.

### The JVM reads its limit

Now run the same program without `-Xmx`:

```bash
run java Hog 2>&1 | grep -v '^\s*at ' | tail -3; echo "exit status: ${PIPESTATUS[0]}"
```

```
allocated 40 MB
allocated 50 MB
Exception in thread "main" java.lang.OutOfMemoryError: Java heap space
exit status: 1
```

This time Java failed politely, with an exception. The JVM looks at its own cgroup when it starts and sizes the heap from the limit, not from the machine's RAM:

```bash
run java -XshowSettings:system -version 2>&1 | grep 'Memory Limit'
```

```
    Memory Limit: 128.00M
```

With a 128 MB limit it chose a 64 MB maximum heap, so the heap filled up before the process reached the cgroup limit. That's the safe direction. Setting `-Xmx` at or above the container limit, as in the first run, turns a catchable error into a silent kill. [Containerize the service](info:containerize) explains how to size the heap with `-XX:MaxRAMPercentage`, leaving room for the memory a JVM uses outside the heap (thread stacks, metaspace, the JIT's code cache).

## CPU: the quota throttles

The CPU controller's hard limit is `cpu.max`: "quota period", in microseconds. `25000 100000` means the group may run for 25 ms in every 100 ms window.

This program burns CPU for three seconds of wall-clock time, then asks the operating system how much CPU time it actually got:

```java
import java.time.Duration;

public class Spin {
    public static void main(String[] args) {
        long end = System.nanoTime() + Duration.ofSeconds(3).toNanos();
        long x = 0;
        while (System.nanoTime() < end) {
            x++;                                    // burn CPU for 3 seconds of wall-clock time
        }
        Duration cpu = ProcessHandle.current().info().totalCpuDuration().orElseThrow();
        System.out.printf("wall 3.0 s, cpu %.2f s (x=%d)%n", cpu.toMillis() / 1000.0, x % 10);
    }
}
```

Compile it the same way (`javac -d . Spin.java`) and run it with `run java Spin`: first with no limit, then with quotas of 50, 25 and 10 percent of one core (`echo "25000 100000" > /sys/fs/cgroup/orders/cpu.max` and so on). A typical run:

| `cpu.max` | CPU time in 3 s of wall time |
|---|---|
| `max` (no limit) | 3.01 s |
| `50000 100000` | 1.54 s |
| `25000 100000` | 0.76 s |
| `10000 100000` | 0.31 s |

The program wasn't slower per instruction. It ran at full speed for its slice of each period and was then **paused** until the next one. The group's statistics show it. The counters add up over every run in the group; these are from a single 25 percent run, so if you ran the 50 percent one first, your numbers will be larger:

```bash
grep -E '^(nr_periods|nr_throttled|throttled_usec)' /sys/fs/cgroup/orders/cpu.stat
```

```
nr_periods 31
nr_throttled 31
throttled_usec 2246056
```

It was throttled in every one of the 31 periods, for 2.2 seconds in total.

This is the source of a nasty production symptom. A service with a tight CPU limit shows modest *average* CPU on a dashboard, yet has latency spikes: a request that arrives just after the group used up its quota waits up to the rest of the period, 75 ms here, before any code runs. If you only graph utilization, you'll go looking for a slow database. Graph throttling too: [Kubernetes observability](info:k8s-observability) shows the query.

The JVM reads the quota as well, and it changes how the JVM sizes itself:

```bash
run java -XshowSettings:system -version 2>&1 | grep -E 'Effective CPU|Quota'
```

```
    Effective CPU Count: 1
    CPU Quota: 25000us
```

The lab machine has 10 cores, but with a quota of a quarter of a core the JVM sees 1 CPU. That number sizes the garbage collector's threads, the common `ForkJoinPool`, and any pool you create from `Runtime.getRuntime().availableProcessors()`. Set CPU limits deliberately, not by accident.

## Processes: the pids limit

`pids.max` caps how many processes the group may hold. Set it to 20 and run a loop that starts 100 background processes:

```bash
echo max > /sys/fs/cgroup/orders/cpu.max
echo 20 > /sys/fs/cgroup/orders/pids.max
run sh -c 'for i in $(seq 1 100); do sleep 30 & echo "child $i"; done' 2>&1 | tail -2
```

```
child 19
sh: 0: Cannot fork
```

The shell plus 19 children is 20, and the 21st `fork` failed. A fork bomb inside this group can't take down the host.

For the pids controller, a **thread counts as a process**. A JVM starts many threads before it runs your `main` (the garbage collector, the JIT compilers, signal handling, finalization). The first task below asks you to find out what that means for a small limit.

## How the limits show up in Docker and Kubernetes

You rarely write these files yourself. Tools write them for you:

| You write | The kernel does |
|---|---|
| `docker run --memory=512m` or `limits: { memory: 512Mi }` | Sets `memory.max`; over it, OOM kill and exit 137 |
| `docker run --cpus=0.5` or `limits: { cpu: 500m }` | Sets `cpu.max` to `50000 100000`; over it, throttling |
| `requests: { cpu: 250m }` | Sets `cpu.weight`: a relative share when the machine is busy |
| `docker run --pids-limit=200` | Sets `pids.max` |

The difference between the two main limits is worth memorizing: **memory limits kill, CPU limits slow.** A memory limit set too low turns a normal spike into a crash. A CPU limit set too low turns it into latency. [Resources, limits and autoscaling](info:resources-autoscaling) shows how Kubernetes uses these numbers to place and protect Pods.

```warn header="Common mistakes"
- **No memory limit at all.** A leak takes down the whole machine and its neighbors, instead of one container.
- **A limit set at average usage.** The service is killed at every peak.
- **Different limits in test and production.** The OOM kill only ever happens in production.
- **Forgetting the page cache.** Files a process reads and writes are cached in memory, and that cache is charged to its cgroup too. The kernel can usually reclaim it, but heavy file I/O makes memory usage look higher than the heap.
```

## Summary

- A cgroup is a directory under `/sys/fs/cgroup`; limits are files in it; a process joins by writing its PID to `cgroup.procs`, and its children are born inside.
- Over `memory.max`, the kernel's OOM killer sends `SIGKILL`: exit status 137, no exception, no cleanup.
- The JVM reads its cgroup and sizes its default heap and CPU count from it. An `-Xmx` above the limit turns an `OutOfMemoryError` into a silent kill.
- Over its `cpu.max` quota, a group is throttled: paused until the next period. Average CPU looks fine while latency spikes; watch `nr_throttled`.
- `pids.max` counts threads as well as processes, and contains fork bombs.
- Docker flags and Kubernetes requests and limits are thin wrappers over these files. Memory limits kill; CPU limits slow.
