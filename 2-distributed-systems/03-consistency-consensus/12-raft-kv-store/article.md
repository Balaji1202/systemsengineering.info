deep: true

---

# A key-value store on Raft

This is a deep dive: it puts a key-value store on top of the Raft node from [Raft safety](info:raft-safety). You can skip it and continue with [the log abstraction](info:log-abstraction).

A deterministic state machine takes commands in and produces state, and replaying the same commands always gives the same state: a bank account fed the same deposits and withdrawals always ends at the same balance. A Raft cluster replicates exactly that idea. The log is the list of commands; every replica applies the same commands in the same order; so every replica reaches the same state. So far our state machine was a list of commands. Now we make it a key-value store, and test what it really guarantees to clients.

## The state machine

```java
import java.util.HashMap;
import java.util.Map;
import java.util.TreeMap;

/** A deterministic key-value state machine with per-client deduplication. */
final class KvStore implements StateMachine {
    private record LastRequest(long seq, String result) {}

    private final Map<String, String> data = new TreeMap<>();
    private final Map<String, LastRequest> lastRequest = new HashMap<>();   // client id -> last request

    /** Commands: "set k v", "get k", "incr k", optionally prefixed with "@client/seq ". */
    @Override
    public String apply(String command) {
        String client = null;
        long seq = 0;
        if (command.startsWith("@")) {
            int space = command.indexOf(' ');
            String[] id = command.substring(1, space).split("/");
            client = id[0];
            seq = Long.parseLong(id[1]);
            LastRequest last = lastRequest.get(client);
            if (last != null && seq <= last.seq()) return last.result();   // a retry: don't apply again
            command = command.substring(space + 1);
        }
        String[] w = command.split(" ", 3);
        String result = switch (w[0]) {
            case "set" -> {
                data.put(w[1], w[2]);
                yield "ok";
            }
            case "get" -> String.valueOf(data.get(w[1]));
            case "incr" -> {
                long value = Long.parseLong(data.getOrDefault(w[1], "0")) + 1;
                data.put(w[1], Long.toString(value));
                yield Long.toString(value);
            }
            default -> "error: unknown command " + w[0];
        };
        if (client != null) lastRequest.put(client, new LastRequest(seq, result));
        return result;
    }

    /** A local read: no coordination, so it may be stale. */
    String read(String key) {
        return data.get(key);
    }
}
```

It plugs into the cluster through the `Supplier<StateMachine>` constructor: `new Cluster(5, seed, KvStore::new)`. Every node gets its own `KvStore`, and a restarted node gets a fresh one that's rebuilt by replaying the log.

### It must be deterministic

Every replica runs `apply` independently, on its own machine, at its own moment. They stay identical only if the same commands give the same results everywhere. So inside `apply`:

- no reading the clock (`System.currentTimeMillis()`, `Instant.now()`);
- no random numbers or UUIDs;
- no calls to other services;
- no iteration over a `HashMap` whose order could differ between JVMs (here, `TreeMap` keeps order fixed);
- no locale-dependent formatting or parsing (`String.format("%,d")` depends on the default locale).

Anything non-deterministic is decided **once**, by the leader or the client, before the command enters the log: the command says `set order:7:paid_at 2026-12-30T10:00:00Z`, not "set it to now".

```warn header="The observer won't catch this"
A non-deterministic `apply` doesn't violate state machine safety as the observer checks it: every node applies the *same command* at each index. The replicas just compute different results from it. You need a check that compares the replicas' **states**; one of the tasks shows this.
```

## The client protocol

The client side is `Cluster.submit` from [the test harness](info:raft-harness): find the leader, `propose` the command, and poll `status(index, term)`:

- `1`: our entry is committed and applied. Return its result.
- `-1`: a different entry now sits at our index (or the log is shorter): a new leader replaced ours, so it was **definitely not committed**. Retrying is safe.
- `0`: not yet. If the deadline passes, the outcome is **unknown**: it may have committed, and only the news was lost.

## Correctness first

The tests are in `KvTests.java`. In them, `kv(node)` is a one-line helper that casts a node's state machine to `KvStore`.

```java
    static void correctness() {
        Cluster c = new Cluster(5, 1, KvStore::new);
        c.waitForLeader(3000);
        int ok = 0;
        for (int i = 0; i < 300; i++) {
            if (c.submitAndWait("set user:" + i + " v" + i, 1000).outcome() == Cluster.Outcome.OK) ok++;
        }
        c.sim.runFor(200);                                     // let followers learn the commit index
        int wrong = 0;
        for (Node node : c.nodes) {
            for (int i = 0; i < 300; i++) if (!("v" + i).equals(kv(node).read("user:" + i))) wrong++;
        }
        System.out.println(ok + "/300 acknowledged; wrong or missing values in 1500 reads: " + wrong
                + "; violations: " + c.observer.violations.size());
    }
```

```
300/300 acknowledged; wrong or missing values in 1500 reads: 0; violations: 0
```

After a short settle, every replica holds every value.

## Three ways to read

The interesting part is reads. We write 200 keys; after each acknowledged write, we immediately read the key on every follower, and then read it again **through the log** as a `get` command:

```java
    static void reads() {
        Cluster c = new Cluster(5, 2, KvStore::new);
        c.waitForLeader(3000);
        int stale = 0, followerReads = 0;
        List<Long> logReadMs = new ArrayList<>();
        for (int i = 0; i < 200; i++) {
            c.submitAndWait("set cart:" + i + " " + i, 1000);
            for (Node node : c.nodes) {                        // right after the acknowledgement
                if (node == c.leader()) continue;
                followerReads++;
                if (!String.valueOf(i).equals(kv(node).read("cart:" + i))) stale++;
            }
            long start = c.sim.now();
            c.submitAndWait("get cart:" + i, 1000);            // a read through the log
            logReadMs.add(c.sim.now() - start);
        }
        Collections.sort(logReadMs);
        System.out.println("follower reads right after an acknowledged write: " + stale + " of "
                + followerReads + " stale");
        System.out.println("reads through the log: median " + logReadMs.get(100) + " ms, max "
                + logReadMs.getLast() + " ms (simulated); local leader read: 0 ms, no messages");
    }
```

```
follower reads right after an acknowledged write: 800 of 800 stale
reads through the log: median 4 ms, max 6 ms (simulated); local leader read: 0 ms, no messages
```

**Every single follower read was stale.** That's not bad luck; it's the protocol. The leader acknowledges a write the moment a majority has *stored* it, and followers learn that it's *committed* only from the leader's next message. Right after the acknowledgement, no follower has applied it yet.

| Read | Cost | Linearizable? |
|---|---|---|
| Local read on a follower | free | no: stale right after every write |
| Local read on the leader | free | almost: a deposed leader that doesn't know it yet serves stale data |
| Through the log | a full replication round (4 ms median here) plus a log entry | yes |
| ReadIndex | one heartbeat round to a majority, no log entry | yes |

A read through the log costs as much as a write and grows the log. **ReadIndex**, from Ongaro's thesis, keeps the guarantee for less: the leader notes its commit index, confirms it's still the leader by getting heartbeat acknowledgements from a majority, waits until it has applied up to the noted index, and then answers from local state. We didn't build it here; it's a good extension, and etcd's linearizable reads work this way.

Choose per operation, and name the choice in your API: `get(key, LINEARIZABLE)` versus `get(key, STALE_OK)`.

## Retries and exactly once

A client that times out doesn't know whether its command committed. If it simply retries, a command that did commit is applied twice. For `set` that's harmless; for `incr` it isn't:

```java
    static void retries() {
        Cluster c = new Cluster(5, 3, KvStore::new);
        c.waitForLeader(3000);
        String r1 = c.submitAndWait("incr visits", 1000).value();
        String r2 = c.submitAndWait("incr visits", 1000).value();     // a plain retry
        String d1 = c.submitAndWait("@cli1/7 incr orders", 1000).value();
        String d2 = c.submitAndWait("@cli1/7 incr orders", 1000).value();   // the same request again
        c.sim.runFor(200);
        StringBuilder everywhere = new StringBuilder();
        for (Node node : c.nodes) everywhere.append(kv(node).read("orders"));
        System.out.println("plain retry: " + r1 + ", " + r2 + " -> visits = " + kv(c.leader()).read("visits"));
        System.out.println("with id:     " + d1 + ", " + d2 + " -> orders = " + kv(c.leader()).read("orders")
                + " on every replica: " + everywhere);
    }
```

```
plain retry: 1, 2 -> visits = 2
with id:     1, 1 -> orders = 1 on every replica: 11111
```

The fix is the idempotency key from [reliability patterns](info:reliability-patterns), moved **inside the state machine**. Each client has an id and numbers its requests. The state machine remembers each client's last sequence number and result; a repeat gets the stored result and changes nothing. Because the table is part of the replicated state, every replica deduplicates identically: the retry's entry is still in the log, and every node skips it the same way. Section 8 of the Raft paper describes this design. A production version also expires old clients, or the table grows forever.

Is this a real problem? The chaos harness from [Raft safety](info:raft-safety) counts writes whose client was told "unknown" but which are in the final state:

```
chaos seed 1: 4964 attempted, 4946 acknowledged, 15 outcome unknown, of which 15 did commit
chaos seed 2: 4511 attempted, 4487 acknowledged, 24 outcome unknown, of which 16 did commit
chaos seed 3: 4190 attempted, 4162 acknowledged, 28 outcome unknown, of which 28 did commit
```

Most "unknown" writes actually committed. Without deduplication, retrying each would have applied it twice.

### The whole program

Here is `KvTests.java` with the three tests above, the `kv` helper, and the chaos count (`Chaos.Report` already records `unknownButCommitted`). Put it in the `raft/` folder next to `KvStore.java`, compile as before, and run `java -cp out KvTests`:

```java
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

public class KvTests {
    public static void main(String[] args) {
        correctness();
        reads();
        retries();
        unknownButCommitted();
    }

    static KvStore kv(Node node) {
        return (KvStore) node.stateMachine;
    }

    static void correctness() {
        Cluster c = new Cluster(5, 1, KvStore::new);
        c.waitForLeader(3000);
        int ok = 0;
        for (int i = 0; i < 300; i++) {
            if (c.submitAndWait("set user:" + i + " v" + i, 1000).outcome() == Cluster.Outcome.OK) ok++;
        }
        c.sim.runFor(200);                                     // let followers learn the commit index
        int wrong = 0;
        for (Node node : c.nodes) {
            for (int i = 0; i < 300; i++) if (!("v" + i).equals(kv(node).read("user:" + i))) wrong++;
        }
        System.out.println(ok + "/300 acknowledged; wrong or missing values in 1500 reads: " + wrong
                + "; violations: " + c.observer.violations.size());
    }

    static void reads() {
        Cluster c = new Cluster(5, 2, KvStore::new);
        c.waitForLeader(3000);
        int stale = 0, followerReads = 0;
        List<Long> logReadMs = new ArrayList<>();
        for (int i = 0; i < 200; i++) {
            c.submitAndWait("set cart:" + i + " " + i, 1000);
            for (Node node : c.nodes) {                        // right after the acknowledgement
                if (node == c.leader()) continue;
                followerReads++;
                if (!String.valueOf(i).equals(kv(node).read("cart:" + i))) stale++;
            }
            long start = c.sim.now();
            c.submitAndWait("get cart:" + i, 1000);            // a read through the log
            logReadMs.add(c.sim.now() - start);
        }
        Collections.sort(logReadMs);
        System.out.println("follower reads right after an acknowledged write: " + stale + " of "
                + followerReads + " stale");
        System.out.println("reads through the log: median " + logReadMs.get(100) + " ms, max "
                + logReadMs.getLast() + " ms (simulated); local leader read: 0 ms, no messages");
    }

    static void retries() {
        Cluster c = new Cluster(5, 3, KvStore::new);
        c.waitForLeader(3000);
        String r1 = c.submitAndWait("incr visits", 1000).value();
        String r2 = c.submitAndWait("incr visits", 1000).value();     // a plain retry
        String d1 = c.submitAndWait("@cli1/7 incr orders", 1000).value();
        String d2 = c.submitAndWait("@cli1/7 incr orders", 1000).value();   // the same request again
        c.sim.runFor(200);
        StringBuilder everywhere = new StringBuilder();
        for (Node node : c.nodes) everywhere.append(kv(node).read("orders"));
        System.out.println("plain retry: " + r1 + ", " + r2 + " -> visits = " + kv(c.leader()).read("visits"));
        System.out.println("with id:     " + d1 + ", " + d2 + " -> orders = " + kv(c.leader()).read("orders")
                + " on every replica: " + everywhere);
    }

    static void unknownButCommitted() {
        for (long seed = 1; seed <= 3; seed++) {
            Chaos.Report r = Chaos.run(seed, 10_000);
            System.out.println("chaos seed " + seed + ": " + r.attempted() + " attempted, " + r.acknowledged()
                    + " acknowledged, " + r.unknown() + " outcome unknown, of which " + r.unknownButCommitted()
                    + " did commit");
        }
    }
}
```

## Guarantees and limits

What this store promises, written the way it should be in its README:

- **Writes are linearizable** and, once acknowledged, survive any failure that leaves a majority.
- **Reads through the log are linearizable.** Local reads are fast and may be stale, on followers always briefly, on a deposed leader for as long as it doesn't know.
- **A timeout means unknown.** Retry with the same client id and sequence number; the store applies each request once.
- **Not built:** durable storage (the simulated disk never fails), snapshots, membership changes, ReadIndex. [Persistence and snapshots](info:persistence-snapshots) covers the first three.

## Summary

- A replicated state machine applies the same committed commands in the same order on every node; `apply` must be deterministic.
- Clients get applied, definitely-not-committed, or unknown; the first two are certain, the third isn't.
- Follower reads right after a write were stale 800 times out of 800, because followers learn the commit index one message later.
- Linearizable reads go through the log or use ReadIndex; local reads trade freshness for speed.
- Retries of unknown outcomes apply commands twice unless the state machine deduplicates by client id and sequence number.
