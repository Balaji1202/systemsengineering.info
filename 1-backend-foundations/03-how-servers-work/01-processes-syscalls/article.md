# Processes, file descriptors and system calls

The orders service is slow on one machine and fine on the others. There's no debugger attached and no screen: a server is a computer running programs, and you reach it through a terminal. You need tools that answer three questions from there:

- What is running, and how busy is it? `ps` and `top`.
- Which connections and files does it have open? `ss` and `lsof`.
- What is it asking the operating system to do right now? `strace`, which prints every request a program makes to the kernel.

You've been using this layer all along without seeing it. When Java throws `BindException: Address already in use`, or a program fails with `Too many open files`, those messages come from the operating system, not from your code. By the end of this article you'll know what they mean and how to look underneath them.

## A Linux lab

Servers run Linux, and some tools in this chapter (`strace`, `ss`, the `/proc` folder) exist only on Linux. On macOS or Windows, run them in a Linux container. Start one from your working folder:

```bash
docker run -it --rm --name linux-lab \
  --cap-add SYS_PTRACE --cap-add NET_ADMIN --cap-add NET_RAW \
  -v "$PWD":/work -w /work \
  eclipse-temurin:25-jdk bash
```

The image is Ubuntu with Java 25 already installed. The `--cap-add` flags allow tracing and packet capture inside the container. Then install the tools:

```bash
apt-get update && apt-get install -y strace iproute2 lsof curl dnsutils tcpdump netcat-openbsd procps
```

`--rm` deletes the container when you exit, so you'll repeat the install next time. Open a second terminal into the same container with `docker exec -it linux-lab bash`.

```smart header="On macOS without a container"
`ps`, `top` and `lsof` work on macOS as they do on Linux. There is no `/proc`: use `lsof -p PID` to list a process's open files. Instead of `ss -tlnp`, use `lsof -iTCP -sTCP:LISTEN -n -P`. macOS has `dtruss` in place of `strace`, but it is blocked by System Integrity Protection, so use the container.
```

## The kernel and system calls

Your program never touches the disk, the network card or another program's memory directly. It asks the **kernel**, the core of the operating system. The kernel owns the real resources, decides who gets them, and hands your program a small handle to use. That's why one buggy program can't corrupt another.

![User space and kernel](processes-syscalls-kernel-boundary.svg)

A program asks the kernel for something through a **system call** (syscall). The ones you'll meet constantly are `open`, `read`, `write`, `close`, `socket`, `accept` and `connect`. Every Java I/O class, from `FileInputStream` to `HttpClient`, ends up making these calls. Each one crosses from your code into the kernel and back. That crossing isn't free, which is why fast servers try to make fewer of them, for example by reading 8 KB at a time instead of one byte.

## Processes

A **process** is a running program with its own private memory. The kernel gives each one a number, its **PID**. List some:

```bash
ps aux | head
```

You'll see your shell, `ps` itself, and in a full system dozens of services. Chrome runs each tab in its own process, so one crashing tab doesn't take down the browser. A Java program is one process. It runs many **threads** inside that process, as we'll see in a moment, but to the kernel it's one PID.

A process is always in some state. The `STAT` column shows it: `R` running, `S` sleeping (waiting for something, such as network data), and occasionally `Z`, a **zombie**: a process that has finished but whose parent hasn't collected its exit status. A few zombies are harmless. Thousands mean the parent has a bug, and you fix the parent: a zombie can't be killed because it's already dead.

## File descriptors

When a process opens something (a file, a pipe, a network connection), the kernel returns a small integer called a **file descriptor**, or **fd**. The process keeps a table of them, and every later `read` or `write` says "do this on fd 7".

Three are open from the start:

- fd 0 is **stdin**
- fd 1 is **stdout**
- fd 2 is **stderr**

So `System.out.println("hi")` ends up as a `write` to fd 1. On Linux, each process's fd table is visible as a folder under `/proc`:

```bash
ls -l /proc/self/fd
```

```
lrwx------ 1 root root 64 Dec 30 04:30 0 -> /dev/pts/0
lrwx------ 1 root root 64 Dec 30 04:30 1 -> /dev/pts/0
lrwx------ 1 root root 64 Dec 30 04:30 2 -> /dev/pts/0
lr-x------ 1 root root 64 Dec 30 04:30 3 -> /proc/14091/fd
```

`/proc/self` means "the process reading this", here `ls`. Its fds 0, 1 and 2 point to your terminal, and fd 3 is the folder `ls` opened to list itself.

The idea that matters most for servers: **a network connection is also a file descriptor**. A server holding 10,000 open connections holds 10,000 file descriptors, and every operating system limits how many one process may have. That's why "too many open files" so often really means "too many connections".

## Sockets: one listener, many connections

A **socket** is one end of a network conversation. A server uses two kinds:

- A **listening socket**, created once, waits on a port such as 8000.
- When a client connects, the kernel completes the connection and the server calls `accept()`. That returns a **new** socket, with a new fd, dedicated to that one client.

So a server with three clients holds one listening fd plus three connection fds. Keep this picture: [DNS, TCP and TLS](info:dns-tcp-tls) builds on it, and it is the heart of [the C10k problem](info:c10k).

## Watch a web server work

The JDK includes a small static web server, `jwebserver`. Serve a folder with it inside the lab container:

```bash
mkdir -p /site && echo "<h1>orders</h1>" > /site/index.html
jwebserver -b 0.0.0.0 -p 8000 -d /site > /tmp/jw.log 2>&1 &
```

Now inspect it from the outside, the way you would a server you didn't write. First find the process and its threads:

```bash
PID=$(pgrep -x jwebserver)
ps -o pid,stat,nlwp,rss,comm -p $PID
```

```
    PID STAT NLWP   RSS COMMAND
   1139 Sl     21 91696 jwebserver
```

`STAT Sl`: sleeping (waiting for a request) and multi-threaded. `NLWP` is the number of threads: 21, for a server that has served nothing yet. Most belong to the JVM itself (garbage collector, compiler). `RSS` is the memory actually in use, in KB: about 90 MB.

Who is listening on port 8000?

```bash
lsof -nP -i :8000
```

```
COMMAND    PID USER FD   TYPE DEVICE SIZE/OFF NODE NAME
jwebserve 1139 root 5u  IPv6 198133      0t0  TCP *:8000 (LISTEN)
```

Process 1139 holds a TCP socket in `LISTEN` state as fd 5. Ask the socket tool the same question:

```bash
ss -tlnp
```

```
State  Recv-Q Send-Q Local Address:Port Peer Address:Port Process
LISTEN 0      50                 *:8000            *:*    users:(("jwebserver",pid=1139,fd=5))
```

The flags mean TCP (`t`), listening (`l`), numeric ports (`n`), show the process (`p`). On a listening socket, `Send-Q` is the **backlog**: how many connections the kernel will hold ready until the program calls `accept`. Here it's 50. `Recv-Q` is how many are waiting right now. We'll watch that number grow in [the C10k problem](info:c10k).

Now look at all of the process's file descriptors:

```bash
ls -l /proc/$PID/fd
```

```
lr-x------  1 root root 64 Dec 30 04:11 0 -> /dev/null
l-wx------  1 root root 64 Dec 30 04:11 1 -> /tmp/jw.log
l-wx------  1 root root 64 Dec 30 04:11 2 -> /tmp/jw.log
lr-x------  1 root root 64 Dec 30 04:11 3 -> /opt/java/openjdk/lib/modules
lrwx------+ 1 root root 64 Dec 30 04:11 4 -> socket:[198131]
lrwx------+ 1 root root 64 Dec 30 04:11 5 -> socket:[198133]
lrwx------  1 root root 64 Dec 30 04:11 6 -> anon_inode:[eventpoll]
lrwx------  1 root root 64 Dec 30 04:11 7 -> anon_inode:[eventfd]
```

Each line is one entry in the table. stdout and stderr go to the log file because we redirected them. fd 3 is the file holding the JDK's classes. fd 5 is the listening socket from `lsof`. fd 6, `eventpoll`, is the kernel object the server uses to wait on many sockets at once; [Threads and event loops](info:threads-event-loops) and [the C10k problem](info:c10k) explain it.

## Tracing system calls

Attach `strace` to the server, then make a request from another terminal:

```bash
strace -f -p $PID -e trace=accept,read,write,openat,close -s 50
```

```bash
curl -s localhost:8000/index.html
```

`-f` follows all threads, `-e trace=` shows only the calls we name, and `-s 50` prints up to 50 characters of each buffer. Here is the output for the second request (the first one also loads time-zone data, which adds noise), trimmed to the lines for this request. You'll also see the JVM's own threads reading files such as `/sys/fs/cgroup/memory.max` in between; ignore them:

```
[pid  1163] accept(5, {sa_family=AF_INET6, sin6_port=htons(33884), ...}) = 8
[pid  1163] read(8, "GET /index.html HTTP/1.1\r\nHost: localhost:8000\r\nUs"..., 8192) = 88
[pid  1163] openat(AT_FDCWD, "/site/index.html", O_RDONLY) = 9
[pid  1163] read(9, "<h1>orders</h1>\n", 16384) = 16
[pid  1163] write(8, "HTTP/1.1 200 OK\r\nDate: Wed, 30 Dec 2026 04:11:42 G"..., 163) = 163
[pid  1163] close(9)                          = 0
[pid  1163] write(1, "0:0:0:0:0:0:0:1 - - [30/Dec/2026:04:11:42 +0000] \""..., 82) = 82
[pid  1163] read(8, "", 8192)                 = 0
[pid  1163] close(8)                          = 0
```

`[pid 1163]` is the id of the thread that made the call. Read it aloud:

1. `accept` on the listening fd 5 returns a new fd, 8, for this client.
2. `read` from fd 8 gets the HTTP request: 88 bytes of plain text.
3. `openat` opens the file to serve as fd 9, and `read` gets its 16 bytes.
4. `write` to fd 8 sends the response headers and body.
5. `close(9)` closes the file, and `write(1, ...)` writes the access log line to stdout.
6. The next `read` from fd 8 returns 0 bytes, which means the client closed its end. The server closes fd 8.

That's a web server. Spring Boot, Tomcat and every framework you'll use sit on top of this same loop of system calls. We build one by hand in [A TCP server and an HTTP parser](info:tcp-server-http-parser).

```warn header="strace slows the program down"
Every traced system call stops the process twice. Traced programs can run many times slower, so don't leave `strace` attached to a busy production server. Use it briefly, filtered with `-e trace=`, or on a copy.
```

## What goes wrong

Four failures you'll meet early, and how to look at each:

**Address already in use.** Two processes can't listen on the same port. Start a second server while the first runs:

```bash
jwebserver -p 8000
```

```
Error: server config failed: java.net.BindException: Address already in use
```

The kernel calls this `EADDRINUSE`; Java wraps it in `BindException`. Find the owner with `lsof -i :8000` or `ss -tlnp`. The usual cause is an old copy of your server still running.

**Too many open files.** The process ran out of file descriptors (`EMFILE`). Either it leaks them (opens files or connections and never closes them), or it really has that many connections. Check the limit with `ulimit -n` and the count with `ls /proc/PID/fd | wc -l`. Watch the count over time: a leak climbs steadily and never falls; real load rises and falls with traffic.

**Exit code 137, or "Killed".** The kernel's out-of-memory killer ended the process for using too much memory (137 is 128 plus signal 9, `SIGKILL`). Check `dmesg | tail` on a machine, or the container's memory limit. For a JVM, the heap is only part of the memory it uses; [Memory](https://balaji1202.github.io/java.info/memory.html) explains the rest.

**Zombies.** State `Z` in `ps`. Fix the parent process.

## Summary

- Programs ask the kernel for everything through system calls: `open`, `read`, `write`, `accept`, `close`.
- A process is a running program with a PID and private memory; a JVM is one process with many threads.
- Every open file, pipe and network connection is a file descriptor, and each process has a limit (`ulimit -n`).
- A server has one listening socket; each `accept` returns a new fd for one client.
- `ps`, `lsof`, `ss`, `/proc/PID/fd` and `strace` let you inspect any server from the outside, without its source code.
- `Address already in use`, `Too many open files` and exit code 137 are messages from the kernel; now you know where to look for each.
