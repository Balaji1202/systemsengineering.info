# Clocks and ordering

Clocks go wrong in small, familiar ways. A user whose laptop clock is a day off gets "token expired" errors. Two devices disagree about the time and a list sorted by client timestamps comes out in the wrong order. Daylight saving produces a chart with a missing hour. Those are small versions of a deep problem: on servers, **clocks aren't reliable, and different machines' clocks don't agree.** Whenever a design says "keep the latest timestamp", ask: whose clock?

## Two kinds of clock

A computer gives you two very different clocks.

- **Time of day** (the wall clock): the date and time. It's synchronized over the network with NTP and can be **adjusted**: stepped forward or backward, changed by an administrator, smeared around a leap second. It can go **backwards**. Use it for display, logs, and coarse scheduling.
- **Monotonic time**: a counter that only goes up, measuring time since some arbitrary point (often boot). Adjustments don't affect it. Use it for **durations and timeouts**. Its value means nothing on another machine.

In Java, `System.currentTimeMillis()` and `Instant.now()` read the wall clock; `System.nanoTime()` is monotonic. Measure intervals with the second:

```java
import java.time.Duration;
import java.time.Instant;

public class Elapsed {
    public static void main(String[] args) throws InterruptedException {
        Instant startedAt = Instant.now();          // wall clock: fine for logs and display
        long start = System.nanoTime();             // monotonic: for measuring

        Thread.sleep(250);                          // the work being timed

        Duration took = Duration.ofNanos(System.nanoTime() - start);
        System.out.println("job started at " + startedAt + ", took " + took.toMillis() + " ms");
    }
}
```

```
job started at 2026-12-30T04:22:54.168100Z, took 253 ms
```

If NTP had stepped the clock back by a second during the sleep, subtracting two `currentTimeMillis()` values would have produced a negative duration. `nanoTime()` would still say about 250 ms.

```warn header="Timeouts on the wall clock"
A timeout computed as `deadline = System.currentTimeMillis() + 5000` fires early if the clock jumps forward, and late (or never) if it jumps back. Compute deadlines with `System.nanoTime()`, or with APIs that take a `Duration` and use monotonic time internally.
```

## Clocks on different machines disagree

Even with NTP, two servers' clocks typically differ by milliseconds, and sometimes by much more after a network problem or a virtual machine pause. There's no global "now".

So you **can't compare timestamps from different machines to decide which event came first.** If event A on machine 1 says 10:00:00.005 and event B on machine 2 says 10:00:00.003, B didn't necessarily happen first; machine 2's clock may simply be behind.

## Last write wins, and loses data

A common rule for conflicting writes is **last write wins** (LWW): keep the one with the later timestamp. Cassandra, for example, keeps the value with the highest write timestamp for each column of a row. It's simple, and with unsynchronized clocks it silently throws data away.

Let's measure it. Writer B really writes 50 ms after writer A, but each stamps the write with its own clock, and the two clocks differ by a random amount:

```java
import java.util.Random;

/** Writer B really writes 50 ms after writer A, but each stamps the write with its own clock. */
public class LastWriteWins {
    public static void main(String[] args) {
        Random random = new Random(11);
        int trials = 100_000;
        for (int skewMs : new int[]{0, 10, 50, 200}) {
            int lost = 0;
            for (int i = 0; i < trials; i++) {
                double offset = random.nextGaussian() * skewMs;   // how far B's clock is from A's
                double stampA = 0;
                double stampB = 50 + offset;                      // B is newer in real time
                if (stampB <= stampA) lost++;                     // LWW keeps A: B's write vanishes
            }
            System.out.printf("clock skew ~%3d ms: %4.1f%% of newer writes silently discarded%n",
                    skewMs, 100.0 * lost / trials);
        }
    }
}
```

```
clock skew ~  0 ms:  0.0% of newer writes silently discarded
clock skew ~ 10 ms:  0.0% of newer writes silently discarded
clock skew ~ 50 ms: 15.9% of newer writes silently discarded
clock skew ~200 ms: 40.1% of newer writes silently discarded
```

With clocks about 50 ms apart, roughly one newer write in six disappears; at 200 ms, two in five. Nothing errors and nothing is logged. The data is simply wrong. Your clocks may be better or worse than this model; the point is that the loss is real and invisible.

## Logical clocks: order without wall time

Often you don't need to know *when* something happened, only **which events could have caused which**. For that there are **logical clocks**, which count events instead of seconds.

### Lamport clocks

Each node keeps a counter:

- On every local event, add one.
- When sending a message, attach the counter.
- When receiving, set the counter to the larger of your own and the message's, plus one.

```java
/** Lamport clocks for three nodes exchanging messages. */
public class Lamport {
    static final class Node {
        final String name;
        long clock;

        Node(String name) {
            this.name = name;
        }

        long localEvent(String what) {
            clock++;
            System.out.println(name + " " + what + " at " + clock);
            return clock;
        }

        long send(String what) {
            return localEvent("sends " + what);        // the message carries this number
        }

        void receive(String what, long stamp) {
            clock = Math.max(clock, stamp) + 1;        // jump past anything the sender had seen
            System.out.println(name + " receives " + what + " at " + clock);
        }
    }

    public static void main(String[] args) {
        Node a = new Node("A"), b = new Node("B"), c = new Node("C");
        long m1 = a.send("'order 7 placed'");
        b.receive("'order 7 placed'", m1);
        long m2 = b.send("'charge order 7'");
        c.receive("'charge order 7'", m2);
        c.localEvent("logs an unrelated metric");
        a.localEvent("updates a cache");               // unrelated to C's events
    }
}
```

```
A sends 'order 7 placed' at 1
B receives 'order 7 placed' at 2
B sends 'charge order 7' at 3
C receives 'charge order 7' at 4
C logs an unrelated metric at 5
A updates a cache at 2
```

The chain "placed, received, charge, received" gets increasing numbers: **if A caused B, A's number is smaller.** The reverse isn't true. A's cache update got 2 and C's metric got 5, yet neither caused the other. A smaller Lamport number doesn't prove causation; it only gives you an order that never contradicts it.

### Version vectors

To tell "B descends from A" apart from "A and B happened independently", a replica keeps **one counter per replica**: a **version vector** (closely related to the vector clock). Compare two vectors entry by entry:

- Every entry of X is less than or equal to Y's: Y **descends from** X, so Y can safely replace X.
- Some entries are bigger in X and others in Y: the versions are **concurrent**. Neither saw the other, and you have a real conflict to resolve (merge them, or keep both and ask), instead of guessing by timestamp.

Dynamo-style stores (the [leaderless replication](info:failover-split-brain#more-than-one-leader) design) use this idea. It's the honest alternative to last write wins: it tells you when you have a conflict instead of hiding it.

### Terms

Raft, the consensus algorithm later in this chapter, uses an even simpler logical clock: the **term**, a number that goes up each time an election starts. Every message carries the sender's term, and a node that sees a higher term knows its own information is out of date. Raft still uses timers to decide *when* to hold an election, but never to decide what's correct. That division (timers for liveness, logical clocks for safety) is the right one.

## Clocks with known error

Google's Spanner takes the opposite approach. Its TrueTime API, backed by GPS receivers and atomic clocks in each data center, returns the time as an **interval** with a known error bound, and a transaction waits out that uncertainty before it commits. It shows what it costs to make wall-clock time safe for ordering: dedicated hardware, and deliberately waiting. Most systems can't do that, so they avoid depending on wall-clock order.

## Safe and unsafe uses of the wall clock

Safe:

- Display and logs.
- Expiry that tolerates seconds of error (a session that ends "about" 30 minutes later).
- Running a job at roughly a given time.

Unsafe:

- Deciding which of two writes wins.
- A lock or lease whose correctness depends on two machines agreeing on the time.
- Ordering events from different machines.
- Anything that breaks if this machine's clock is wrong.

For a lease, the holder measures the lease length on **its own monotonic clock**, and correctness comes from **fencing**, which the [next article](info:process-pauses-fencing) explains, not from trusting that clocks agree.

```smart header="Use the database's clock"
When several application servers need one notion of "now" for a single row (a lease that expires, a job that is due), compute it in the database: `UPDATE jobs SET lease_until = now() + interval '30 seconds' ...`. Every server then uses the same clock. It's still a clock, so it can't order events across machines, but it removes skew between your app servers from the picture.
```

## Summary

- The wall clock (`currentTimeMillis`, `Instant.now`) can jump, even backwards. Measure durations and timeouts with the monotonic clock (`nanoTime`).
- Clocks on different machines disagree, so timestamps from different machines can't order events.
- Last write wins with timestamps silently drops newer writes: about one in six at 50 ms of skew in our simulation.
- Lamport clocks give an order consistent with causation; version vectors detect concurrent writes; Raft's terms order leaders. None of them needs synchronized clocks.
- Making wall time safe for ordering takes special hardware and waiting (Spanner). Most systems design so they don't need it.
