# Resource limits

Performance budgets and chaos tests are habits you apply to your own code. Limits are the same idea for code you **don't** control: you decide in advance what each run may consume, and then you **prove** the limits hold by attacking them. A limit you've never exceeded on purpose is a hope.

Here you build a small supervisor in Java that runs untrusted shell scripts in containers with every limit from [running code you didn't write](info:sandboxing), then throw ten hostile programs at it.

## One mechanism per resource

| Resource | Mechanism | What it stops |
|---|---|---|
| Wall-clock time | The supervisor kills the run from outside | Infinite loops, hangs, `sleep` forever |
| CPU | cgroup CPU quota | Hogging cores, crypto-mining |
| Memory | cgroup memory limit, no swap | Memory bombs and leaks |
| Processes | cgroup pids limit | Fork bombs |
| Output | The supervisor reads at most N bytes | Log flooding, memory exhaustion in the supervisor |
| Disk | Read-only root plus a size-limited tmpfs | Filling the host disk, tampering, persistence |
| File descriptors | `RLIMIT_NOFILE` | Exhausting the descriptor table |
| Network | An empty network namespace | Exfiltration, scanning, reaching internal services |
| Privileges | Non-root user, no capabilities, no privilege escalation | Mounting, creating devices, `ptrace` |

You need **all** of them, because each stops something the others can't:

- A timeout doesn't stop a fork bomb: it fills the process table in milliseconds, long before any deadline.
- A memory limit doesn't stop a quiet infinite loop.
- A process limit is what protects the host from fork bombs, because without it children spawn faster than anything can kill them.
- An output cap matters because the **supervisor** collects the output, and an unbounded read is a denial-of-service attack on the supervisor itself.

[Cgroups](info:cgroups) showed how the kernel enforces CPU, memory and process limits. Docker exposes each as a flag, which makes it a convenient way to apply them all.

## A supervisor around docker run

The supervisor starts a container with every limit set, reads its output with a cap, enforces the timeout from outside, and classifies how the run ended:

```java
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

public class Supervisor {
    record Limits(long timeoutMs, String memory, String cpus, int pids, String scratch, int maxOutput) {}
    record Outcome(String status, int exitCode, long millis, String output) {}

    static Outcome run(String script, Limits lim) throws Exception {
        String name = "sbx-" + UUID.randomUUID().toString().substring(0, 8);
        var cmd = List.of("docker", "run", "--name", name,
                "--network", "none",                              // no network at all
                "--read-only", "--tmpfs", "/tmp:size=" + lim.scratch(),  // read-only root, small scratch
                "--memory", lim.memory(), "--memory-swap", lim.memory(), // no swap to hide in
                "--cpus", lim.cpus(),
                "--pids-limit", String.valueOf(lim.pids()),
                "--ulimit", "nofile=256:256",
                "--user", "65534:65534",                          // nobody
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "busybox:1.37", "sh", "-c", script);
        long start = System.nanoTime();
        Process p = new ProcessBuilder(cmd).redirectErrorStream(true).start();
        var out = new ByteArrayOutputStream();
        Thread reader = Thread.ofVirtual().start(() -> drain(p.getInputStream(), out, lim.maxOutput()));

        String status;
        if (!p.waitFor(lim.timeoutMs(), TimeUnit.MILLISECONDS)) {
            // killing the docker CLI would NOT stop the container: kill the container itself
            new ProcessBuilder("docker", "kill", name).start().waitFor();
            p.waitFor();
            status = "timeout";
        } else {
            status = p.exitValue() == 0 ? "ok" : "exit";
        }
        reader.join();
        long ms = (System.nanoTime() - start) / 1_000_000;
        String oom = inspect(name, "{{.State.OOMKilled}}");
        new ProcessBuilder("docker", "rm", "-f", name).start().waitFor();
        if (oom.equals("true")) status = "oom-killed";
        return new Outcome(status, p.exitValue(), ms, out.toString().strip());
    }

    // keep reading so the program never blocks on a full pipe, but keep only the first max bytes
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

    static String inspect(String name, String format) throws Exception {
        Process p = new ProcessBuilder("docker", "inspect", "-f", format, name).start();
        String s = new String(p.getInputStream().readAllBytes()).strip();
        p.waitFor();
        return s;
    }

    public static void main(String[] args) throws Exception {
        var lim = new Limits(3_000, "64m", "0.5", 20, "4m", 2_000);
        var attacks = new LinkedHashMap<String, String>();
        attacks.put("well-behaved", "echo hello from $(id -u)");
        attacks.put("infinite loop", "while :; do :; done");
        attacks.put("fork bomb", "for i in $(seq 100); do sleep 30 & done; wait; echo survived");
        attacks.put("memory hog", "x=$(head -c 200000000 /dev/zero | tr '\\0' a); echo ${#x}");
        attacks.put("flood stdout", "yes 'all work and no play'");
        attacks.put("fill the disk", "dd if=/dev/zero of=/tmp/big bs=1M count=100 2>&1 | tail -1");
        attacks.put("write the root fs", "echo evil > /bin/evil");
        attacks.put("reach the network", "wget -q -T 2 -O- http://1.1.1.1/ 2>&1");
        attacks.put("open many files", "i=0; while [ $i -lt 1000 ]; do eval \"exec $((i+10))</dev/null\" || break; i=$((i+1)); done; echo opened $i");
        attacks.put("become root", "id -u; mount -t tmpfs none /mnt 2>&1; mknod /tmp/x c 1 1 2>&1");

        System.out.printf("%-18s %-11s %5s %7s  %s%n", "attack", "status", "exit", "ms", "output (first 70 chars)");
        for (var a : attacks.entrySet()) {
            Outcome o = run(a.getValue(), lim);
            String first = o.output().replace('\n', ' ');
            System.out.printf("%-18s %-11s %5d %7d  %s%n", a.getKey(), o.status(), o.exitCode(), o.millis(),
                    first.substring(0, Math.min(70, first.length())) + "  [" + o.output().length() + " bytes]");
        }
    }
}
```

Run it on any machine with Docker (pull `busybox:1.37` first, so download time doesn't count against the timeout):

```bash
docker pull busybox:1.37
java Supervisor.java
```

A typical run on a laptop:

```
attack             status       exit      ms  output (first 70 chars)
well-behaved       ok              0      88  hello from 65534  [16 bytes]
infinite loop      timeout       137    3042    [0 bytes]
fork bomb          exit            2      58  sh: can't fork: Resource temporarily unavailable  [48 bytes]
memory hog         oom-killed    137     649    [0 bytes]
flood stdout       timeout       137    3128  all work and no play all work and no play all work and no play all wor  [2000 bytes]
fill the disk      ok              0      73  4194304 bytes (4.0MB) copied, 0.000982 seconds, 4.0GB/s  [55 bytes]
write the root fs  exit            1      88  sh: can't create /bin/evil: Read-only file system  [49 bytes]
reach the network  exit            1     107  wget: can't connect to remote host (1.1.1.1): Network is unreachable  [68 bytes]
open many files    exit            1     123  sh: eval: line 0: dup2(3,256): Bad file descriptor  [50 bytes]
become root        exit            1     137  65534 mount: permission denied (are you root?) mknod: /tmp/x: Operatio  [85 bytes]
```

Every hostile program was contained, and each by the mechanism meant for it:

- The **infinite loop** and the **output flood** ran until the supervisor killed them at about 3 seconds. The flood's output stopped at exactly 2,000 bytes, while the supervisor kept draining the pipe so the program couldn't block on it.
- The **fork bomb** hit the 20-process limit: `can't fork`.
- The **memory hog** was killed by the kernel at 64 MB; the supervisor learned it was an OOM kill from Docker's `OOMKilled` state, not just from exit code 137, which a timeout produces too.
- **Filling the disk** wrote exactly 4 MB (4,194,304 bytes), the size of the tmpfs, and `dd` reported success for what it managed to write.
- The **root filesystem** is read-only, the **network** is unreachable (the container has only a loopback interface), descriptors stop at **256**, and as user 65534 with no capabilities, `mount` and `mknod` are refused.

The timings depend on your machine; the containment outcomes shouldn't.

```warn header="Killing the docker CLI doesn't stop the container"
`docker run` is just a client talking to the Docker daemon. If the supervisor's timeout destroys that client process, the container keeps running, and keeps using its CPU quota, with nobody watching. Stop the container itself (`docker kill <name>`), which is why every run gets a unique name. The same trap exists with any runtime where the process you started isn't the process doing the work.
```

## Report precisely what happened

The supervisor's classification is a feature, not a detail. Users, operators, and a model that wrote the code all need to know *why* a run stopped: `ok`, `exit` with a code, `oom-killed`, `timeout`, output truncated, or the sandbox failed to start. Return a **short, bounded message** ("the program was stopped after 3 seconds"), so a model can adapt its next attempt, and count each outcome in a **metric**. A rising rate of OOM kills or timeouts tells you about workload fit, or about abuse.

## Limits for the platform, not just the run

Per-run limits bound one run. A platform also needs:

- **Concurrent sandboxes per user and per tenant**, and a **start rate**, so one account can't occupy the whole pool. A task below builds this.
- **Total lifetime** per run and per session, and an **idle timeout**.
- **Disk and network bandwidth** (cgroup `io` limits, traffic shaping) where runs share hardware.
- **GPU memory and time**, if runs get GPUs.
- **Package installs**: `pip install` or `mvn` inside a run means network access and running other people's code; use pre-built images or a vetted mirror ([supply chain security](info:supply-chain)).

## Detect abuse, don't just bound it

Limits cap the damage of each run; **patterns** reveal intent. Thousands of runs an hour from one account. Every run pinned at its CPU quota (mining). Repeated connection attempts. Repeated privilege errors (someone probing for an escape). Alert on per-tenant run rate, CPU-seconds, outcome counts, denied network attempts and blocked system calls. Free tiers attract bots that want free compute; signup verification, quotas and anomaly detection are part of the design.

## Make limits testable

Keep the attack suite as a **regression test** that runs in CI against the real sandbox, and assert the *specific* outcome of each attack, not just "it failed": a run that failed because the sandbox couldn't start looks just like a contained attack if you only check the exit code. Every new runtime image, tool or limit change must pass the same hostile programs, and every abuse you see in production becomes a new test.

```warn header="Limits that silently don't apply"
A typo in a cgroup path, a flag your runtime version ignores, a default that overrides yours: limits fail silently. The attack suite is how you find out before an attacker does.
```

## Summary

- Decide each run's budget in advance, one mechanism per resource: timeout, CPU, memory, processes, output, disk, file descriptors, network and privileges.
- Enforce time limits from outside, and kill the actual workload, not just the client process that launched it.
- Cap the output the supervisor reads, and keep draining the pipe.
- Classify every outcome precisely, return bounded messages, and export metrics per outcome.
- Add platform limits (per-tenant concurrency, start rate, lifetimes), and watch for abuse patterns.
- Keep the attack suite as a regression test that asserts each specific containment outcome.
