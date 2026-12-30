deep: true

---

# Learning from Jepsen

This is a deep dive: it builds a small linearizability checker and runs it against the [key-value store](info:raft-kv-store). You can skip it and continue with [the log abstraction](info:log-abstraction).

Reading a bug report written by an expert is one of the fastest ways to learn a field. For distributed databases, the best-known body of such reports is **Jepsen**, by Kyle Kingsbury, published at jepsen.io since 2013: independent analyses of databases, queues and coordination services, run under crashes, network partitions, process pauses and clock faults, with the results published in the open. Reading a few of them changes how you read any vendor's claim of "strong consistency".

## The method

A Jepsen test does five things:

1. **Set up a cluster** of the system under test, often five nodes.
2. **Run clients** that perform operations concurrently: reads, writes, compare-and-set, transactions.
3. **Inject faults** while they run: kill nodes, partition the network, pause processes, skew clocks.
4. **Record a history:** for every operation, when it was invoked, when it returned, and its outcome.
5. **Check the history** against the consistency model the system claims: linearizability, serializability, snapshot isolation, and so on.

Each operation in the history has one of three outcomes:

- **ok:** it definitely happened;
- **fail:** it definitely didn't;
- **info:** it may or may not have happened, typically a timeout.

You've built most of this already: the chaos harness from [Raft safety](info:raft-safety) is steps 1 to 3, and its `OK`, `NOT_COMMITTED` and `UNKNOWN` outcomes are exactly ok, fail and info. What's missing is the history and the checker. The harness checks "acknowledged writes survive"; a linearizability checker also checks what every **read** returned, which is where stale-read bugs hide.

Jepsen's own tooling is a Clojure library. Its linearizability checker is called Knossos; for transactional databases, Kingsbury and Peter Alvaro's **Elle** (published in 2020) infers isolation anomalies from histories of transactions over lists and sets.

## What a linearizability checker does

Recall the definition from [consistency models](info:consistency-models): the system must behave as if each operation took effect at one instant between its invocation and its completion. A checker searches for such an order. Given the history, it looks for a single sequence of all the operations that:

- **respects real time:** if operation X completed before operation Y was invoked, X comes first;
- **is legal for the object:** for a register, every read returns the value of the most recent write before it in the sequence.

If one exists, the history is linearizable. If the search exhausts every possibility, it isn't.

Unknown operations get special treatment. A write with outcome "info" may have taken effect at any point after it was invoked, or never. So it never constrains anything else, and the search may leave it out.

Here's that search, for one register, in Java. It's the classic search by Wing and Gong (1993), plus a cache of states already explored, the improvement that later work, notably Gavin Lowe's, showed makes it practical:

```java
import java.util.HashSet;
import java.util.List;
import java.util.Objects;
import java.util.Set;

/** A brute-force linearizability checker for one register (Wing and Gong's search, with memoization). */
final class Linearizability {
    enum Kind { WRITE, READ }

    static final long UNKNOWN = Long.MAX_VALUE;     // completion time of a write whose outcome is unknown

    /** One operation. Times are logical: every invoke and completion gets a distinct, increasing number. */
    record Op(int client, Kind kind, String value, long invoke, long complete) {}

    static boolean check(List<Op> ops, String initial) {
        if (ops.size() > 63) throw new IllegalArgumentException("too many operations for a long bitmask");
        return search(ops, 0L, initial, new HashSet<>());
    }

    /** done: bitmask of operations already placed in the order; value: the register after them. */
    private static boolean search(List<Op> ops, long done, String value, Set<String> failed) {
        boolean finished = true;
        long horizon = Long.MAX_VALUE;               // the earliest completion among pending operations
        for (int i = 0; i < ops.size(); i++) {
            if ((done & 1L << i) != 0) continue;
            if (ops.get(i).complete() != UNKNOWN) finished = false;
            horizon = Math.min(horizon, ops.get(i).complete());
        }
        if (finished) return true;                   // unknown writes may simply never have happened
        if (!failed.add(done + "|" + value)) return false;
        for (int i = 0; i < ops.size(); i++) {
            Op op = ops.get(i);
            if ((done & 1L << i) != 0) continue;
            if (op.invoke() > horizon) continue;     // another op finished before this one began
            if (op.kind() == Kind.READ && !Objects.equals(op.value(), value)) continue;   // illegal read
            String next = op.kind() == Kind.WRITE ? op.value() : value;
            if (search(ops, done | 1L << i, next, failed)) return true;
        }
        return false;
    }
}
```

At each step, the candidates for "next" are the pending operations that were invoked before the earliest completion among the pending ones (the **horizon**): anything invoked later must come after that operation. A read can go next only if it returns the current value. The `failed` set remembers states (which operations are placed, and the register's value) that already led nowhere, so the search doesn't explore them twice. The worst case is still exponential, which is why real checkers split histories by key and keep them short. Ours handles up to 63 operations.

## Running it against the cluster

The test runs three clients against one key, `x`, in the [key-value store](info:raft-kv-store). Each client does 20 operations, randomly a write of a unique value or a read. Every invocation and completion takes the next number from a logical clock, so the times in the history are distinct and ordered. Writes and log reads go through `submit`; the third experiment instead reads instantly from a follower's local state.

```java
    /** Three clients, 20 operations each, on one register "x". Returns the checker's verdict. */
    static String run(boolean followerReads, boolean chaos) {
        Cluster c = new Cluster(5, 9, KvStore::new);
        c.waitForLeader(3000);
        List<Linearizability.Op> history = new ArrayList<>();
        long[] clock = {0};
        for (int k = 0; k < 3; k++) {
            int client = k;
            int[] count = {0};
            Runnable[] next = new Runnable[1];
            next[0] = () -> {
                if (count[0]++ == 20) return;
                boolean write = c.sim.random.nextBoolean();
                long invoke = ++clock[0];
                if (!write && followerReads) {
                    Node follower = null;
                    for (Node node : c.nodes) if (node.up && node.role != Role.LEADER) follower = node;
                    String value = ((KvStore) follower.stateMachine).read("x");
                    history.add(new Linearizability.Op(client, Linearizability.Kind.READ, value, invoke, ++clock[0]));
                    c.sim.after(1, next[0]);
                    return;
                }
                String value = "v" + client + "-" + count[0];
                c.submit(write ? "set x " + value : "get x", 300, r -> {
                    long complete = ++clock[0];
                    if (write && r.outcome() == Cluster.Outcome.OK) {
                        history.add(new Linearizability.Op(client, Linearizability.Kind.WRITE, value, invoke, complete));
                    } else if (write && r.outcome() == Cluster.Outcome.UNKNOWN) {
                        history.add(new Linearizability.Op(client, Linearizability.Kind.WRITE, value, invoke,
                                Linearizability.UNKNOWN));
                    } else if (!write && r.outcome() == Cluster.Outcome.OK) {
                        String read = r.value().equals("null") ? null : r.value();
                        history.add(new Linearizability.Op(client, Linearizability.Kind.READ, read, invoke, complete));
                    }                                    // a failed write or failed read had no effect
                    c.sim.after(1, next[0]);
                });
            };
            c.sim.after(1, next[0]);
        }
        if (chaos) {                                     // cut the leader off, then heal
            c.sim.after(30, () -> {
                int l = c.leader().id;
                c.net.partition(new int[]{l, (l + 1) % 5}, new int[]{(l + 2) % 5, (l + 3) % 5, (l + 4) % 5});
            });
            c.sim.after(600, c.net::heal);
        }
        c.sim.runFor(5000);
        long unknown = history.stream().filter(o -> o.complete() == Linearizability.UNKNOWN).count();
        return history.size() + " ops (" + unknown + " unknown) -> linearizable: "
                + Linearizability.check(history, null);
    }
```

The `main` method first checks the small textbook history from [consistency models](info:consistency-models), then runs the three experiments:

```
textbook history: true; with a stale read after the write: false
reads through the log:        60 ops (0 unknown) -> linearizable: true
reads through the log + chaos: 58 ops (1 unknown) -> linearizable: true
reads from followers:         60 ops (0 unknown) -> linearizable: false
```

- **Reads through the log** are linearizable, as Raft promises.
- **Under a partition** that cuts the leader off for half a second, still linearizable. Two operations failed outright and were left out of the history (they had no effect), and one write ended "unknown"; the checker allowed for it both happening and not.
- **Follower reads** aren't linearizable. The checker found no order explaining the history: some read returned an older value after a newer write had been acknowledged. That's the stale read from [the key-value store](info:raft-kv-store), now proven by a tool that knows nothing about Raft.

That last point is where the approach gets its strength. The checker only looks at what clients observed. It doesn't trust the implementation's own description of itself, which is exactly the position you're in when you evaluate someone else's database.

### The whole program

The checker goes in `Linearizability.java`, and the test in `JepsenTests.java`, both in the `raft/` folder. Here is the whole test, with the `main` method and the textbook history; run it with `java -cp out JepsenTests`:

```java
import java.util.ArrayList;
import java.util.List;

public class JepsenTests {
    public static void main(String[] args) {
        textbook();
        System.out.println("reads through the log:        " + run(false, false));
        System.out.println("reads through the log + chaos: " + run(false, true));
        System.out.println("reads from followers:         " + run(true, false));
    }

    static void textbook() {
        var W = Linearizability.Kind.WRITE;
        var R = Linearizability.Kind.READ;
        // client 1 writes 5 over [1, 4]; client 2 reads during the write; client 3 reads after it
        var ok = List.of(new Linearizability.Op(1, W, "5", 1, 4),
                new Linearizability.Op(2, R, "0", 2, 3),
                new Linearizability.Op(3, R, "5", 5, 6));
        var bad = List.of(new Linearizability.Op(1, W, "5", 1, 4),
                new Linearizability.Op(2, R, "0", 2, 3),
                new Linearizability.Op(3, R, "0", 5, 6));
        System.out.println("textbook history: " + Linearizability.check(ok, "0")
                + "; with a stale read after the write: " + Linearizability.check(bad, "0"));
    }

    /** Three clients, 20 operations each, on one register "x". Returns the checker's verdict. */
    static String run(boolean followerReads, boolean chaos) {
        Cluster c = new Cluster(5, 9, KvStore::new);
        c.waitForLeader(3000);
        List<Linearizability.Op> history = new ArrayList<>();
        long[] clock = {0};
        for (int k = 0; k < 3; k++) {
            int client = k;
            int[] count = {0};
            Runnable[] next = new Runnable[1];
            next[0] = () -> {
                if (count[0]++ == 20) return;
                boolean write = c.sim.random.nextBoolean();
                long invoke = ++clock[0];
                if (!write && followerReads) {
                    Node follower = null;
                    for (Node node : c.nodes) if (node.up && node.role != Role.LEADER) follower = node;
                    String value = ((KvStore) follower.stateMachine).read("x");
                    history.add(new Linearizability.Op(client, Linearizability.Kind.READ, value, invoke, ++clock[0]));
                    c.sim.after(1, next[0]);
                    return;
                }
                String value = "v" + client + "-" + count[0];
                c.submit(write ? "set x " + value : "get x", 300, r -> {
                    long complete = ++clock[0];
                    if (write && r.outcome() == Cluster.Outcome.OK) {
                        history.add(new Linearizability.Op(client, Linearizability.Kind.WRITE, value, invoke, complete));
                    } else if (write && r.outcome() == Cluster.Outcome.UNKNOWN) {
                        history.add(new Linearizability.Op(client, Linearizability.Kind.WRITE, value, invoke,
                                Linearizability.UNKNOWN));
                    } else if (!write && r.outcome() == Cluster.Outcome.OK) {
                        String read = r.value().equals("null") ? null : r.value();
                        history.add(new Linearizability.Op(client, Linearizability.Kind.READ, read, invoke, complete));
                    }                                    // a failed write or failed read had no effect
                    c.sim.after(1, next[0]);
                });
            };
            c.sim.after(1, next[0]);
        }
        if (chaos) {                                     // cut the leader off, then heal
            c.sim.after(30, () -> {
                int l = c.leader().id;
                c.net.partition(new int[]{l, (l + 1) % 5}, new int[]{(l + 2) % 5, (l + 3) % 5, (l + 4) % 5});
            });
            c.sim.after(600, c.net::heal);
        }
        c.sim.runFor(5000);
        long unknown = history.stream().filter(o -> o.complete() == Linearizability.UNKNOWN).count();
        return history.size() + " ops (" + unknown + " unknown) -> linearizable: "
                + Linearizability.check(history, null);
    }
}
```

## What the reports teach

Read across many published analyses and the same kinds of finding recur. Look for these patterns rather than memorizing specific results, which change as vendors fix things:

- **Claims stronger than the system delivers,** found under partitions or crashes. "Strongly consistent" often meant "when nothing goes wrong".
- **Lost acknowledged writes** after a failover, from weak replication defaults.
- **Stale reads,** usually because reads bypassed the consensus protocol for speed, the way our follower reads did.
- **Split brain:** two nodes acting as leader at once.
- **Correctness that depends on clocks,** failing under clock skew.
- **Documentation that left out the conditions** under which a guarantee holds.
- **Fixes that took several rounds,** because the first fix covered one interleaving.
- **The same system safe with one configuration and unsafe with another.**

The writing style is worth copying too. Each analysis states exactly what was tested (versions, configuration, faults), what was observed, and what couldn't be concluded. That's the standard to hold your own test reports and postmortems to.

## Questions to ask about any consistency claim

1. **Which model, precisely?** Linearizable, serializable, snapshot isolation? Per key, or across keys?
2. **Under what conditions?** With default settings, or only with a special configuration?
3. **What happens during a partition, a crash, a failover?** Can acknowledged writes be lost? Who can still write?
4. **Do reads go through consensus,** or can they be stale?
5. **What does a timeout mean?** Does the system deduplicate retries?
6. **Does correctness depend on clocks?**
7. **What's the evidence?** Formal verification, Jepsen-style testing, years of production use, or a blog post?

## Summary

- Jepsen tests real systems by running concurrent clients under injected faults, recording a history with ok, fail and info outcomes, and checking it against the claimed model.
- A linearizability checker searches for one order of operations that respects real time and the object's semantics; unknown writes may land anywhere after their invocation, or nowhere.
- Our checker confirmed that reads through the Raft log are linearizable, even under a partition, and that follower reads are not.
- The published analyses repeatedly find guarantees that hold only in the good case. Ask which model, under which conditions, and with what evidence.
