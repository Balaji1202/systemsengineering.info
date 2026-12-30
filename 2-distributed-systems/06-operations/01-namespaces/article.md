# Namespaces: what a process can see

A commit to the orders service reaches users through a chain of machinery: a container image, a CI pipeline, an orchestrator that runs copies of it, and alerts that fire when it misbehaves. This chapter teaches that machinery, starting at the bottom. [Docker for Java applications](https://balaji1202.github.io/java.info/docker.html) showed how to package a service into an image and run it. Here you open the box and ask: what *is* a running container?

The surprising answer is that there is no "container" object in Linux at all. A container is an **ordinary process** that the kernel shows a restricted view of the machine. Two containers on one machine are two processes on one kernel, yet each sees only its own files, its own process list, and its own network interfaces. The kernel feature that gives a process its own private view is the **namespace**.

## What a namespace is

A namespace wraps one global resource of the machine and gives the processes inside it their own copy. A process in a new PID namespace sees its own set of process IDs; a process in a new network namespace sees its own network interfaces and ports.

Linux has several kinds. These six matter most:

| Namespace | What the process gets its own copy of |
|---|---|
| PID | Process IDs and the process list |
| Network (net) | Network interfaces, routing tables, ports |
| Mount (mnt) | The list of mounted filesystems |
| UTS | The hostname |
| User | User and group IDs (root inside can be an ordinary user outside) |
| IPC | Shared memory and message queues |

Every process belongs to exactly one namespace of each kind. Most processes on a machine share the initial ones. A container runtime starts your process in fresh ones.

## A Linux shell to experiment in

Namespaces are a Linux feature, so you need a Linux machine. If you're on a Mac or Windows, Docker Desktop already runs a small Linux virtual machine, and a throwaway container is the easiest way in. Make an empty folder on your own machine, `cd` into it, and run:

```bash
docker run --rm -it --name ns-lab --hostname lab \
  --cap-add SYS_ADMIN --cap-add NET_ADMIN \
  --security-opt seccomp=unconfined --security-opt apparmor=unconfined \
  -v "$PWD":/lab -w /lab \
  eclipse-temurin:25-jdk bash
```

The `-v "$PWD":/lab` flag shares that folder with the container as `/lab`, and `-w /lab` starts the shell there. The image has no text editor, so you'll write Java files in the folder with your usual editor, and they appear inside the lab at once.

Inside it, install two small tools:

```bash
apt-get update && apt-get install -y curl iproute2
```

A container is itself a set of namespaces, and we're going to create more namespaces inside it. That works: namespaces nest. For the rest of this article, "the host" means this lab shell.

```warn header="Lab flags only"
`--cap-add SYS_ADMIN` and `seccomp=unconfined` remove protections that Docker normally applies, because creating namespaces needs them. That's fine for a throwaway lab container. Never run a real service with them. Docker's default restrictions exist for exactly the reasons this article explains.
```

The tool we'll use is `unshare`. It runs a command in new namespaces of the kinds you ask for.

## The PID namespace: a private process tree

```bash
unshare --pid --fork --mount-proc sh -c 'echo "inside: my PID is $$"; ps -o pid,comm'
```

```
inside: my PID is 1
    PID COMMAND
      1 sh
      2 ps
```

Inside the new PID namespace the shell believes it's process **1**, the first process of the system, and `ps` shows only the shell and itself. The host still sees that same shell, under a different, larger number. The kernel keeps both numbers for the same process.

Two flags deserve a word:

- `--fork` makes `unshare` start the command as a child. A process can't move itself into a new PID namespace; only its children are born there. Container runtimes face the same rule, as you'll see in [Build a tiny container runtime](info:container-runtime).
- `--mount-proc` mounts a fresh `/proc`. Tools like `ps` read the process list from `/proc`, and without a fresh one they'd still read the host's.

Java sees the same view. Save this as `WhoAmI.java` in the shared folder:

```java
import java.nio.file.Files;
import java.nio.file.Path;

public class WhoAmI {
    public static void main(String[] args) throws Exception {
        System.out.println("pid       : " + ProcessHandle.current().pid());
        System.out.println("processes : " + ProcessHandle.allProcesses().count());
        System.out.println("hostname  : " + Files.readString(Path.of("/proc/sys/kernel/hostname")).strip());
    }
}
```

Run it on the host, then in new PID and UTS namespaces:

```bash
java WhoAmI.java
unshare --pid --fork --mount-proc --uts sh -c 'hostname orders-box; exec java WhoAmI.java'
```

```
pid       : 489
processes : 2
hostname  : lab

pid       : 1
processes : 1
hostname  : orders-box
```

The JVM in the namespace is PID 1, sees one process (itself), and has its own hostname. Nothing in Java's API changed; the kernel simply answers differently.

```smart header="Why PID 1 matters"
PID 1 has special duties. The kernel doesn't apply default signal actions to it, so a PID 1 that installs no handler for `SIGTERM` simply ignores it. It must also reap "zombie" children whose parents died. When PID 1 exits, the kernel kills every other process in the namespace. This is why a shell script as a container's main process can make `docker stop` hang for ten seconds and then kill it, and why [Containerize the service](info:containerize) uses the exec form of `ENTRYPOINT`, so that the JVM itself is PID 1 and gets the signal.
```

## The network namespace: a private network stack

```bash
unshare --net ip -brief link
```

```
lo               DOWN           00:00:00:00:00:00 <LOOPBACK>
```

Compare with the host:

```bash
ip -brief link
```

```
lo               UNKNOWN        00:00:00:00:00:00 <LOOPBACK,UP,LOWER_UP>
eth0@if111       UP             42:f0:98:9d:1a:7e <BROADCAST,MULTICAST,UP,LOWER_UP>
```

A fresh network namespace has only a loopback interface, and even that is switched off. There's no `eth0`, so there's no way out:

```bash
unshare --net curl -s -m 3 https://example.com; echo "curl exit $?"
```

```
curl exit 6
```

Exit code 6 means curl couldn't even resolve the host name. To connect a namespace to the world, a runtime creates a **veth pair**, a virtual cable with one end inside the namespace and one end on the host, and attaches the host end to a bridge. That's what Docker does for every container it starts.

Because each network namespace has its own ports, two processes can listen on the same port without clashing. Let's start two web servers on port 8080, each in its own namespace. The JDK ships a tiny static file server, `jwebserver`, which is handy here:

```bash
mkdir -p /srv/v1 /srv/v2
echo "orders v1" > /srv/v1/index.html
echo "orders v2" > /srv/v2/index.html

unshare --net sh -c 'ip link set lo up && exec jwebserver -b 127.0.0.1 -p 8080 -d /srv/v1' > /tmp/v1.log 2>&1 &
unshare --net sh -c 'ip link set lo up && exec jwebserver -b 127.0.0.1 -p 8080 -d /srv/v2' > /tmp/v2.log 2>&1 &
```

Both start: neither fails with "address already in use". To talk to them, we need to get *into* their namespaces. `nsenter` runs a command inside the namespaces of an existing process:

```bash
V1=$(pgrep -f '^jwebserver.*srv/v1')
V2=$(pgrep -f '^jwebserver.*srv/v2')
nsenter --target $V1 --net curl -s http://127.0.0.1:8080/
nsenter --target $V2 --net curl -s http://127.0.0.1:8080/
curl -s http://127.0.0.1:8080/; echo "host: curl exit $?"
```

```
orders v1
orders v2
host: curl exit 7
```

Same address, same port, different servers. The host's own loopback has nothing on 8080 (exit code 7 is "connection refused").

This is exactly why many containers on one machine can all listen on 8080: each has its own port space, and Docker's `-p 9001:8080` forwards a host port into one of them. It's also why containers in a Kubernetes Pod reach each other on `localhost`: a Pod is a group of containers that share one network namespace ([Kubernetes](info:kubernetes) covers Pods).

```smart header="Debugging with nsenter"
`nsenter` is a real production tool. Many images contain no shell and no debugging tools, but from the host you can run the host's tools inside a container's network namespace: `nsenter --target <pid> --net ss -tlnp` lists what the container is listening on, using the host's `ss`.
```

## The UTS and mount namespaces

The UTS namespace holds the hostname:

```bash
unshare --uts sh -c 'hostname orders-box; echo "inside: $(hostname)"'; echo "outside: $(hostname)"
```

```
inside: orders-box
outside: lab
```

The mount namespace holds the list of mounts. Inside a new one, a process can mount and unmount filesystems without the host seeing it. Combined with changing the root directory to an unpacked image, this gives a container its own filesystem: its `/` is the image, not the host's disk. [Container images](info:container-images) explains what's in that directory.

## Seeing a process's namespaces

Every process lists its namespaces under `/proc/<pid>/ns`. Each entry names a namespace by an inode number; two processes in the same namespace show the same number:

```bash
ls -l /proc/self/ns | awk '{print $9, $10, $11}' | grep -E '^(mnt|net|pid|uts) '
unshare --net --uts sh -c 'ls -l /proc/self/ns' | awk '{print $9, $10, $11}' | grep -E '^(mnt|net|pid|uts) '
```

```
mnt -> mnt:[4026533417]
net -> net:[4026533421]
pid -> pid:[4026533420]
uts -> uts:[4026533418]

mnt -> mnt:[4026533417]
net -> net:[4026533630]
pid -> pid:[4026533420]
uts -> uts:[4026533629]
```

The second process has new `net` and `uts` numbers and shares `mnt` and `pid` with the first. "Being in a container" is nothing more than having different numbers here.

## What namespaces don't isolate

Put the namespaces together and you have most of a container: its own process tree, network stack, filesystem view, hostname and, optionally, users. Two important things are missing.

**The kernel is shared.** Every container on a machine makes system calls into the same Linux kernel. A kernel bug that lets a process break out of its namespaces breaks out of every container on that machine. A virtual machine runs its own kernel behind hardware virtualization, which is a much stronger wall. That's why platforms that run untrusted code (including code written by an AI agent) use extra sandboxing such as gVisor or Firecracker microVMs; see [Sandboxing](info:sandboxing).

**Resource usage isn't limited.** A process in its own namespaces can still use every CPU and all the memory on the machine. Seeing less isn't the same as using less. Limits come from a second kernel feature, the subject of [the next article](info:cgroups).

```warn header="Root in a container is root"
Without a user namespace, user ID 0 inside a container is user ID 0 on the host. If a process running as root escapes the container, it's root on the machine. Run services as a non-root user (the `USER` line in your Dockerfile), and never mount the Docker socket (`/var/run/docker.sock`) into a container: whoever controls that socket controls every container on the host, and through them the host itself.
```

When you're done, leave the lab shell with `exit`. The `--rm` flag removes the container.

## Summary

- A container is an ordinary Linux process started in its own **namespaces**. There's no container object in the kernel.
- Each namespace kind isolates one resource: PID (process list), net (interfaces and ports), mount (filesystem view), UTS (hostname), user (user IDs), IPC.
- `unshare` creates namespaces; `nsenter` enters an existing process's namespaces; `/proc/<pid>/ns` shows which namespaces a process is in.
- Separate network namespaces are why many containers can listen on the same port, and a shared one is why containers in a Pod talk over `localhost`.
- PID 1 in a namespace ignores signals it has no handler for and must reap zombies, which is why the JVM should be PID 1 in its container.
- Namespaces share one kernel and don't limit resources. Limits come from cgroups; stronger isolation needs sandboxes or VMs.
