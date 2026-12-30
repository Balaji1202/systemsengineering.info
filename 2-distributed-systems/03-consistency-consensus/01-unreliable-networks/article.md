# Unreliable networks and timeouts

A service sends a request to another service, and the request times out. Did the other side get it? Did it do the work? There's no way to tell from here. Networks lose, delay, and duplicate messages, and "it worked on my machine" says nothing about a busy data center. This chapter follows that fact to its conclusion. In a system made of several machines, **every interaction** can fail in ways that don't exist inside one program, and some of those failures look exactly like success.

Over the next articles we'll work through why that is hard (networks, clocks, pauses), what guarantees a system can still offer (consistency models, CAP), and how a group of machines can agree on one history despite all of it (consensus and Raft). The goal is that you can explain to a colleague how a cluster of five machines keeps serving writes when two of them die, why it stops when three die, and why an old leader that was cut off can't corrupt the data.

It all starts with one uncomfortable fact about the network.

## More outcomes than "returned" or "threw"

In one program, a function call either returns a result or throws. Across a network, a request has more possible fates:

- It's **lost**: the other side never sees it.
- It's **delayed**: it arrives much later, maybe after you gave up.
- It arrives and is **processed**, but the **reply is lost**: the work happened and you don't know it.
- The other machine is **slow**, not dead, and answers eventually.
- The other machine **crashes** halfway through.
- Messages arrive **out of order**, or **twice**.

From the sender's side, a lost request and a lost reply look the same: nothing comes back. A timeout fires, and you **can't tell whether the operation happened**.

![A lost request and a lost reply look the same to the sender](unreliable-networks-lost-reply.svg)

That single fact explains most of the techniques in this chapter and the next ones: idempotency keys, retries with deduplication, leases, fencing tokens and consensus.

## You can't tell slow from dead

When machine A hasn't heard from machine B for a while, there are three possibilities:

1. B crashed.
2. B is alive but slow: a garbage-collection pause, an overloaded CPU, a congested network.
3. The network between them is broken, and B is fine.

From A's side all three look identical. A can only **suspect** that B failed, after a **timeout**. That's what a **failure detector** is: a component that turns "I haven't heard from you in a while" into "I think you're dead". It's never certain.

## The trade-off, measured

How long should the timeout be? Let's simulate it. A node sends a heartbeat every 100 ms. The network delay is usually around 5 ms, with a long tail, and 0.2 percent of messages stall for 0.3, 0.8 or 2 seconds, the way they do behind a GC pause, a full queue or a packet retransmission. The receiver declares the sender dead when a heartbeat is more than `timeout - 100` ms late.

```java
import java.util.Random;

/** How many false "node is dead" alarms per hour does each timeout raise? */
public class FailureDetector {
    static final Random random = new Random(11);

    /** One network delay in ms: usually ~5 ms, with a long tail and rare multi-second stalls. */
    static double delay() {
        double d = Math.exp(Math.log(5) + 0.9 * random.nextGaussian());   // log-normal around 5 ms
        if (random.nextDouble() < 0.002) {                                // 0.2% of messages stall
            d += new double[]{300, 800, 2000}[random.nextInt(3)];
        }
        return d;
    }

    public static void main(String[] args) {
        int heartbeatMs = 100;
        int perHour = 3600 * 1000 / heartbeatMs;                          // 36,000 heartbeats
        for (int timeout : new int[]{150, 250, 500, 1000, 3000}) {
            int falseAlarms = 0;
            for (int i = 0; i < perHour; i++) {
                // The next heartbeat is due 100 ms after the last one; if it is more than
                // (timeout - 100) ms late, the detector declares the node dead.
                if (delay() > timeout - heartbeatMs) falseAlarms++;
            }
            System.out.printf("timeout %4d ms: %3d false alarms per hour, a real crash noticed after ~%d ms%n",
                    timeout, falseAlarms, timeout);
        }
    }
}
```

Run it with `java FailureDetector.java`:

```
timeout  150 ms: 245 false alarms per hour, a real crash noticed after ~150 ms
timeout  250 ms:  78 false alarms per hour, a real crash noticed after ~250 ms
timeout  500 ms:  48 false alarms per hour, a real crash noticed after ~500 ms
timeout 1000 ms:  32 false alarms per hour, a real crash noticed after ~1000 ms
timeout 3000 ms:   0 false alarms per hour, a real crash noticed after ~3000 ms
```

This is a toy model with made-up but plausible delays, so read the shape, not the numbers. A short timeout notices a real crash quickly and raises false alarms all the time. A long timeout is quiet, and leaves the system without a leader, or sending traffic to a dead machine, for seconds.

**There is no correct timeout, only a trade-off.** The right value depends on what a false alarm costs (for a database, a failover and a short outage) against what slow detection costs (users waiting).

Systems improve on a fixed threshold in three ways:

- **Adaptive timeouts.** Learn the normal delay distribution and set the threshold a few deviations above it. The "phi accrual" failure detector, used by Cassandra and Akka, outputs a suspicion level instead of a yes/no.
- **More than one observer.** Before acting, ask other machines whether they can reach B. A lone observer with a bad link shouldn't trigger a failover.
- **Cheap false alarms.** If a wrong suspicion costs little (a request is retried elsewhere), you can afford a short timeout.

```warn header="A timeout is not proof"
A timeout tells you that no answer arrived in time. It doesn't tell you the operation failed. Code that treats a timed-out payment request as "not charged" and charges again has turned a network hiccup into a double charge.
```

## Retries need idempotency

Since a timeout doesn't say whether the operation happened, a retry may repeat it. The rules from [reliability patterns](info:reliability-patterns) apply directly:

- Make the operation **idempotent**: an idempotency key stored under a unique constraint, so the second attempt finds the first one's result.
- Retry with **jittered exponential backoff**, so a thousand clients don't retry in lockstep.
- Cap the number of attempts and the total time.

The same holds inside a replicated database. A client whose write timed out may retry a write that did in fact commit. In the optional [Raft key-value store](info:raft-kv-store) deep dive you'll count exactly how many writes end up committed even though their client was told "timed out", and fix it with deduplication.

## Partial failure and gray failure

A single machine tends to fail cleanly: the process crashes. A distributed system fails **partially**. One machine's disk is slow. One network link drops 5 percent of packets. One process is hung but still answers its health check.

That last kind is called **gray failure**, and it's the most expensive to diagnose, because every component's own monitoring says "fine". Defenses:

- Health checks that exercise real work (run a query, not just "is the process up").
- End-to-end synthetic requests that travel the whole path a user's request takes.
- Percentiles instead of averages: a slow 1 percent disappears in an average.
- Comparing nodes with each other (**outlier detection**): one node at three times the p99 of its siblings is sick, even if its own numbers look "normal".

## Choosing timeouts in practice

- **Choose each timeout from that call's latency distribution.** If a dependency's p99 is 80 ms, a 30-second timeout protects nothing, and a 50 ms one fails on every slow request.
- **Keep inner timeouts shorter than outer ones.** If your handler has 2 seconds, a 5-second timeout on a call inside it means the work continues after your caller gave up.
- **Don't let a brief hiccup trigger expensive action.** A failover on every 200 ms stall gives you a "flapping" leader, which is worse than a slow one.

```smart header="Deadlines travel"
Many RPC systems pass a **deadline** with the request ("answer by 12:00:01.250") instead of a timeout. Every service along the path uses the remaining time, so nobody keeps working on a request whose caller already gave up.
```

## Summary

- Across a network, a request can be lost, delayed, duplicated, reordered, or processed with the reply lost. A lost request and a lost reply look identical to the sender.
- A timeout can only make you **suspect** failure. Crashed, slow, and cut off look the same from outside.
- Short timeouts detect crashes fast and raise many false alarms; long ones are quiet and slow. Pick per call, from measured latency, and make false alarms cheap.
- A timed-out operation may have happened, so retries need idempotency.
- Gray failures (slow disks, lossy links, hung processes that pass health checks) need end-to-end checks, percentiles, and comparison between nodes.
