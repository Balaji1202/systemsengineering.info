deep: true

---

# Fault injection

This is a deep dive: it takes the chaos harness from [Raft safety](info:raft-safety) and turns it into a testing campaign. You can skip it and continue with [the log abstraction](info:log-abstraction).

Some bugs appear only when something fails at the wrong moment: a node crashes mid-write, a link drops one message. Waiting for production to show them is expensive, so distributed systems engineers provoke them on purpose: crash nodes and break the network at random while clients write, then check what the clients were promised. That's **fault injection**, and this article is about doing it well: verifying the right things, making failures reproducible, running enough of it, and knowing what it still can't tell you.

## Verify what clients were promised

A weak harness checks that "the cluster is still running" or "no exceptions were thrown". A useful one checks **client-visible guarantees**. Our `Chaos.run` checks:

- **Acknowledged means durable:** every write a client was told succeeded is in the final state.
- **Exactly once:** no command appears twice.
- **Replicas agree:** every node applied the same sequence.
- **No safety violation** seen by the observer.

And it deliberately does **not** check that unacknowledged writes are absent. Their outcome is legitimately unknown. Jepsen, which the [next article](info:jepsen) covers, records the same three outcomes: ok, fail, and "info" (unknown).

Here's one 20-second run, printed in full by a small program that runs the same seed twice. Put it in the `raft/` folder with the rest:

```java
/** One chaos run, printed in full, twice: the same seed must give the same report. */
public class ChaosReport {
    public static void main(String[] args) {
        long seed = Long.parseLong(args[0]);
        for (int i = 0; i < 2; i++) {
            long start = System.nanoTime();
            Chaos.Report r = Chaos.run(seed, 20_000);
            System.out.printf("chaos for 20 s (seed %d): %d crashes, %d partitions, %d elections, highest term %d%n",
                    seed, r.crashes(), r.partitions(), r.elections(), r.highestTerm());
            System.out.printf("writes: %d attempted, %d acknowledged, %d unknown (%d of them committed)%n",
                    r.attempted(), r.acknowledged(), r.unknown(), r.unknownButCommitted());
            System.out.printf("after healing: replicas identical %s, acknowledged missing %d, applied twice %d, violations %d%n",
                    r.identical(), r.missing(), r.duplicated(), r.violations().size());
            System.out.printf("(%d ms of real time)%n%n", (System.nanoTime() - start) / 1_000_000);
        }
    }
}
```

Compile as before, and run it with `java -cp out ChaosReport 42`. The real-time line varies from machine to machine; everything else is the same everywhere:

```
chaos for 20 s (seed 42): 10 crashes, 8 partitions, 10 elections, highest term 44
writes: 9922 attempted, 9887 acknowledged, 35 unknown (28 of them committed)
after healing: replicas identical true, acknowledged missing 0, applied twice 0, violations 0
(73 ms of real time)

chaos for 20 s (seed 42): 10 crashes, 8 partitions, 10 elections, highest term 44
writes: 9922 attempted, 9887 acknowledged, 35 unknown (28 of them committed)
after healing: replicas identical true, acknowledged missing 0, applied twice 0, violations 0
(25 ms of real time)
```

Three things to read:

1. **Safety held** through 10 crashes and 8 partitions.
2. **28 of the 35 "unknown" writes did commit.** Their clients gave up while the entry was replicated, or the leader lost leadership before it could answer. Clients that retried blindly would have applied each twice; that's why the [key-value store](info:raft-kv-store) deduplicates.
3. **10 elections, highest term 44.** Terms are burned by split votes and by isolated nodes timing out over and over ([leader election](info:leader-election)).

## Reproducibility is a feature

The two reports are identical, down to the last write: same seed, same run. That's the payoff of the deterministic simulation from [the test harness](info:raft-harness). When seed 742 fails, you can rerun seed 742 with extra logging, add a print in the handler you suspect, or step through it in a debugger, and the failure happens again, every time.

With real threads, a seed can only fix the *schedule of faults*, not the timing of messages, so a failure found at random may never be seen again. If you can't use a simulation, at least print the seed and log every fault with its time, so a failure can be analyzed after the fact.

## A campaign

Speed is the other payoff: a 20-second run takes tens of milliseconds. So instead of three seeds, run a thousand:

```java
import java.util.ArrayList;
import java.util.List;
import java.util.function.Consumer;

/** Many seeds, one bug switch, one fault mix. Usage: java Campaign <bug> <seeds> [lossy,no-noop] */
public class Campaign {
    public static void main(String[] args) {
        String bug = args[0];
        int seeds = Integer.parseInt(args[1]);
        boolean lossy = args.length > 2 && args[2].contains("lossy");
        boolean noNoOp = args.length > 2 && args[2].contains("no-noop");
        switch (bug) {
            case "none" -> {}
            case "figure8" -> Bugs.COMMIT_OLD_TERMS = true;
            case "vote" -> Bugs.FORGET_VOTE_ON_RESTART = true;
            case "restriction" -> Bugs.NO_ELECTION_RESTRICTION = true;
            case "two" -> Bugs.COMMIT_WITH_TWO = true;
            default -> throw new IllegalArgumentException(bug);
        }
        Consumer<Cluster> setup = c -> {
            if (noNoOp) for (Node node : c.nodes) node.appendNoOp = false;
            if (lossy) {
                c.net.lossRate = 0.05;
                c.net.duplicateRate = 0.02;
            }
        };
        long start = System.nanoTime();
        List<Long> failing = new ArrayList<>();
        for (long seed = 1; seed <= seeds; seed++) {
            Chaos.Report r = Chaos.run(seed, 10_000, setup);
            if (!r.clean()) failing.add(seed);
        }
        long ms = (System.nanoTime() - start) / 1_000_000;
        System.out.printf("bug=%s faults=%s: %d of %d seeds failed %s (%.1f s)%n", bug,
                (lossy ? "crash+partition+loss+dup" : "crash+partition") + (noNoOp ? ", no no-op" : ""), failing.size(), seeds,
                failing.size() > 10 ? failing.subList(0, 10) + "..." : failing, ms / 1000.0);
    }
}
```

Run it as `java -cp out Campaign none 1000`, `java -cp out Campaign restriction 1000`, `java -cp out Campaign figure8 1000 lossy`, and so on. A typical run on a laptop (each line is 1,000 runs of 10 simulated seconds; the seed counts are the same on any machine, the real times in parentheses aren't):

```
bug=none faults=crash+partition: 0 of 1000 seeds failed [] (13.5 s)
bug=none faults=crash+partition+loss+dup: 0 of 1000 seeds failed [] (5.0 s)
bug=restriction faults=crash+partition: 880 of 1000 seeds failed [1, 2, 3, 4, 5, 7, 8, 9, 10, 11]... (6.8 s)
bug=two faults=crash+partition: 629 of 1000 seeds failed [2, 3, 4, 5, 7, 8, 9, 16, 17, 19]... (7.7 s)
bug=figure8 faults=crash+partition: 0 of 1000 seeds failed [] (13.1 s)
bug=figure8 faults=crash+partition+loss+dup: 0 of 1000 seeds failed [] (5.9 s)
bug=vote faults=crash+partition: 0 of 1000 seeds failed [] (17.4 s)
bug=vote faults=crash+partition+loss+dup: 0 of 1000 seeds failed [] (4.5 s)
```

- **Correct Raft** passed 2,000 runs, including ones where 5 percent of messages were lost and 2 percent duplicated.
- **The blatant bugs** were caught in most runs: 880 of 1,000 without the election restriction, 629 of 1,000 when committing on two nodes. Even here, a third of the runs of a catastrophically broken algorithm passed.
- **The Figure 8 bug and the forgotten vote**: 0 of 2,000 each. Twenty thousand simulated seconds of chaos, and neither appeared.

So volume alone didn't find them. Then we removed one more rule: the leader's no-op.

```
bug=none faults=crash+partition, no no-op: 154 of 1000 seeds failed [8, 13, 14, 29, 48, 63, 64, 66, 73, 76]... (5.9 s)
bug=figure8 faults=crash+partition, no no-op: 3 of 1000 seeds failed [354, 387, 743] (6.3 s)
```

Two separate lessons are hiding in these two lines.

**The Figure 8 bug appears, rarely.** With the no-op off, 3 seeds in 1,000 show state machine safety violations, the exact failure from the hand-built test in [Raft safety](info:raft-safety). The no-op had been closing the window almost completely (a task in that article explains why). A rule can look unnecessary in testing precisely because another rule nearly covers for it.

**Correct Raft "fails" without the no-op**, in 154 seeds, and it isn't a safety bug. Replaying seed 8 shows "replicas DIVERGED, 1 acknowledged write missing, 0 violations". At the end of the run, every node restarts and forgets its commit index. The new leader may commit only entries from its own term by counting, and with no no-op and no more client writes, it has none. So nothing is ever committed again, and restarted followers never re-apply anything. That's a **liveness** failure: everything is still safe, and nothing moves. It's also exactly why Raft has the no-op. A harness that reports liveness and safety failures the same way sends you hunting for a safety bug that doesn't exist; when a run fails, read *what* failed.

## More kinds of faults

Crashes and clean partitions are the start. Each new kind of fault finds a different class of bug:

| Fault | How to add it in the simulation | Typical bugs it finds |
|---|---|---|
| Message loss | `net.lossRate` | Missing retries, stuck replication |
| Duplication | `net.duplicateRate` | Double-counted votes, non-idempotent handlers |
| Reordering | Random delays already reorder | Stale replies acted on |
| Asymmetric partitions | `net.block(from, to)` | Leaders that can send but never hear back |
| Slow node | Add delay to one node's messages | Timeouts tuned too tight, followers that never catch up |
| Process pause | Stop delivering to a node, keep its state, then resume | Zombie leaders, lease logic |
| Disk faults | Drop the last unflushed writes on crash, tear the last record | Missing `fsync`, bad recovery ([persistence and snapshots](info:persistence-snapshots)) |
| Clock jumps | Skew one node's timer deadlines | Timeouts on the wall clock |

Add them one at a time, run each for a long campaign, and keep the campaigns running in CI on a schedule, with new seeds each night.

## Test the harness, too

A harness that never fails proves nothing. The bug switches are how we know ours works: with the election restriction removed, it catches the bug in 88 percent of runs. Every time you add a check or a fault, break the implementation on purpose and confirm the harness notices. And write down what it can't see; [the test harness](info:raft-harness) has a task for exactly that.

## What goes wrong

- **A gentle harness:** rare faults, short runs, few seeds.
- **Checking only that the system is alive,** not what clients were promised.
- **Treating unacknowledged writes as failed.**
- **Crashing more than a minority,** then reporting "no progress" as a bug.
- **No seed, or nondeterminism leaking in,** so a failure can't be replayed.
- **Lumping liveness and safety failures together.**

## Summary

- Verify client-visible guarantees: acknowledged writes survive, nothing is applied twice, replicas agree, no safety violation. Unacknowledged writes are unknown.
- Most "unknown" writes in our runs actually committed, which is why retries need deduplication.
- A deterministic simulation makes every run replayable and fast enough to run thousands.
- A thousand seeds caught blatant bugs in most runs and the Figure 8 bug in only 3 of 1,000, and only with the no-op disabled; the forgotten vote never appeared in 2,000.
- Separate liveness failures from safety failures, add fault types one at a time, and prove the harness can fail.
