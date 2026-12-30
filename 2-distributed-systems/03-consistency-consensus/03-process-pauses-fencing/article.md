# Process pauses and fencing

A server process can be **frozen for seconds** without knowing it, then continue as if nothing happened. While it was frozen, the lock it held may have expired and another process may have taken over its work. When it wakes, it acts on a stale picture of the world.

## Why a process freezes

- **Garbage collection.** A stop-the-world collector on a large heap can pause every application thread for hundreds of milliseconds or more (see [garbage collection](https://balaji1202.github.io/java.info/garbage-collection.html)).
- **The virtual machine** is paused, or live-migrated to another host.
- **The operating system** swaps the process's memory to disk, or an overloaded machine doesn't schedule it.
- **An operator or a tool** sends `SIGSTOP`; a developer closes a laptop lid.
- **A slow disk** or a blocking system call.

The process can't notice its own pause: from its point of view, no time passed between one instruction and the next.

## Measuring pauses

You can detect pauses from the outside of the pause: a loop that should run every 100 ms and checks how long it actually took.

```java
/** A loop that should run every 100 ms, and reports when it didn't. */
public class PauseDetector {
    public static void main(String[] args) throws InterruptedException {
        System.out.println("pid " + ProcessHandle.current().pid());
        long last = System.nanoTime();
        while (true) {
            Thread.sleep(100);
            long now = System.nanoTime();
            long gapMs = (now - last) / 1_000_000;
            if (gapMs > 300) System.out.println("paused: " + gapMs + " ms between iterations");
            last = now;
        }
    }
}
```

Start it with `java PauseDetector.java`. It prints its process id and then loops until you press Ctrl+C. From another terminal, freeze it for two seconds:

```bash
kill -STOP <pid>; sleep 2; kill -CONT <pid>
```

```
pid 42279
paused: 2036 ms between iterations
```

The program noticed only *after* it woke up. A version of this loop that exports the largest gap as a metric is a cheap, honest pause detector for any service.

## The zombie lease holder

A **lease** is a lock with an expiry: "you own this job for 10 seconds". The holder renews it with heartbeats while it works; if the renewals stop, the lease runs out and someone else can take over. You built leases for job workers in [workers, leases and fencing tokens](info:workers-leases). They handle a holder that **crashes**. Here is the classic bug they don't handle, with a client that holds a lease and writes a report to storage:

1. Client A takes the lease and gets ready to write.
2. A **pauses** for 15 seconds (a long GC).
3. The lease expires. The lock service gives it to client B.
4. B writes the report.
5. A wakes up. As far as it knows, it still holds the lease (it checked a moment ago, before the pause). It writes, **overwriting B's work.**

Checking "do I still hold the lease?" right before the write doesn't help. A can pause *between* the check and the write, and the check is stale by the time the write happens. There's no line of client code that closes this gap.

The same thing happens to **leaders**. An old leader that was paused or cut off from the network wakes up and keeps acting like the leader, sending commands that conflict with the new one's. It's a zombie: dead to the cluster, but still walking.

## Fencing tokens

The fix moves the check from the client to the **resource**. Every lease comes with a **fencing token**: a number that grows with each lease granted. The storage remembers the highest token it has accepted and **rejects any write with a lower one**.

![A paused client's write is rejected by its fencing token](process-pauses-fencing-token.svg)

In Java, with a virtual thread standing in for the paused client:

```java
import java.util.concurrent.atomic.AtomicLong;

/** A lease with fencing tokens, and storage that checks them. */
public class Fencing {
    /** Hands out leases; every new lease gets a larger token. */
    static final class LockService {
        private final AtomicLong nextToken = new AtomicLong(33);

        long acquire(String client) {
            long token = nextToken.getAndIncrement();
            System.out.println(client + " acquires the lease, token " + token);
            return token;
        }
    }

    /** The resource enforces the fence: it rejects any token older than the newest it has seen. */
    static final class Storage {
        private long highestToken = -1;
        private String contents = "";

        synchronized boolean write(String client, long token, String data) {
            if (token < highestToken) {
                System.out.println(client + " writes with token " + token + ": REJECTED (seen " + highestToken + ")");
                return false;
            }
            highestToken = token;
            contents = data;
            System.out.println(client + " writes with token " + token + ": accepted");
            return true;
        }
    }

    public static void main(String[] args) throws InterruptedException {
        LockService locks = new LockService();
        Storage storage = new Storage();

        long tokenA = locks.acquire("A");
        Thread a = Thread.ofVirtual().start(() -> {
            try {
                Thread.sleep(500);                       // a long GC pause; the lease expires meanwhile
            } catch (InterruptedException e) {
                return;
            }
            storage.write("A", tokenA, "report v1");     // A still believes it holds the lease
        });

        Thread.sleep(100);                               // the lease service gives up on A
        long tokenB = locks.acquire("B");
        storage.write("B", tokenB, "report v2");
        a.join();
        System.out.println("storage holds: " + storage.contents);
    }
}
```

```
A acquires the lease, token 33
B acquires the lease, token 34
B writes with token 34: accepted
A writes with token 33: REJECTED (seen 34)
storage holds: report v2
```

A still *believes* it owns the lease, and it doesn't matter. Safety no longer depends on what a client believes about itself; the resource decides, with a check that's atomic with the write.

You've met this before if you built the [job workers with leases](info:workers-leases): the attempt number in `UPDATE ... WHERE attempts = ?` is a fencing token, and the `WHERE` clause is the storage-side check.

## What fencing needs

Fencing works only if four things hold. Each one is a place real designs go wrong:

1. **The token only ever goes up.** It comes from the same place that grants the lease, in the same atomic step: a database sequence, an incremented column, a Raft term. A token made from the wall clock fails the moment two machines' clocks disagree ([clocks](info:clocks)).
2. **Every write carries it.** The token travels with the request to the resource, all the way down. A write path that forgets it is unfenced.
3. **The resource checks it atomically with the write.** "Read the highest token, compare, then write" in two steps has the same gap the client had. Use a conditional write: one `UPDATE ... WHERE`, one compare-and-set.
4. **The resource remembers the highest token it has seen**, durably, and rejects anything lower. Equal is fine: it's the current holder writing again.

When the resource **can't** check tokens, such as a third-party API or an email provider, you can't fence it. Then make the write harmless to repeat instead: send an [idempotency key](info:reliability-patterns) so the provider recognizes a second attempt, or record the outcome somewhere you *can* fence and reconcile.

```warn header="A lock is not enough for correctness"
A distributed lock (Redis `SET NX PX`, a database advisory lock, a ZooKeeper node) is fine for **efficiency**: it stops two workers from doing the same work most of the time. If two holders at once would **corrupt data**, the lock alone isn't safe, because the holder can pause past its expiry. The resource must check a fencing token.
```

## Fencing in real systems

- **Databases:** conditional writes, `UPDATE ... WHERE version = ?` (the [optimistic locking](https://balaji1202.github.io/java.info/optimistic-locking.html) pattern) or `WHERE fence_token <= ?`.
- **Object stores:** conditional puts with a precondition on the object's version or ETag.
- **Coordination services and logs:** epoch numbers. Kafka gives each transactional producer an epoch, and the brokers reject writes from a producer whose epoch has been bumped by a newer instance.
- **Consensus:** in Raft, the **term** is the fencing token. Every message carries the sender's term; a node rejects messages from a lower term, and a leader that sees a higher term steps down at once. A paused old leader can't overwrite anything, however long it slept, because nobody accepts its term.

The principle: **never rely on a client being sure it's still the owner. Make the resource check.**

## Living with pauses

- **Size leases with pauses in mind.** A 10-second lease means any pause longer than that causes a takeover, so fencing isn't optional.
- **Reduce pause risk.** Tune the garbage collector, size heaps sensibly, don't let the machine swap, watch for noisy neighbors.
- **Measure.** Export the pause detector's largest gap, and the JVM's GC pause times, as metrics. A service that "randomly" loses leases usually has pauses nobody graphed.

## Summary

- A process can freeze for seconds (GC, VM pauses, swapping, `SIGSTOP`) without noticing, then act on stale beliefs.
- A lease holder or leader can't protect itself by checking before acting: it can pause between the check and the act.
- **Fencing tokens** fix this: every lease gets a larger number, every write carries it, and the resource rejects writes with an older one in the same atomic step as the write.
- A resource that can't check tokens can't be fenced; make writes to it idempotent instead.
- Locks alone are for efficiency; correctness needs a check at the resource.
- Raft's term is a fencing token: messages from an older term are rejected, so a zombie leader can't do harm.
