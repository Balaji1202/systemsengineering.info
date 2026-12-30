deep: true

---

# Raft safety

This is a deep dive: it completes the Raft node from [log replication](info:log-replication) with the commit rule, and then removes Raft's rules one at a time to see what each one protects. You can skip it and continue with [the log abstraction](info:log-abstraction).

The fastest way to understand why a lint rule exists is to turn it off and watch what breaks. We'll do that to Raft. Each safety rule is a line of code that looks optional, and each exists because a specific disaster happens without it. We'll switch rules off, run a chaos test, and learn two things: which disasters the test catches, and, just as important, which ones it doesn't.

## The commit rule

The last piece of the node decides when an entry is committed:

```java
    void advanceCommit() {
        int need = Bugs.COMMIT_WITH_TWO ? 2 : n / 2 + 1;                 // a majority, counting me
        for (int index = lastIndex(); index > commitIndex; index--) {
            if (!Bugs.COMMIT_OLD_TERMS && log.get(index).term() != currentTerm) break;   // only MY term
            int count = 1;
            for (int p = 0; p < n; p++) {
                if (p != id && matchIndex[p] >= index) count++;
            }
            if (count >= need) {
                commitIndex = index;
                applyCommitted();
                break;
            }
        }
    }
```

Scanning down from the end of the log, the leader looks for the highest index stored on a majority (itself plus enough followers' `matchIndex`). Two details matter, and each has a bug switch:

1. **A majority**, `n / 2 + 1`, not "at least two". `Bugs.COMMIT_WITH_TWO` replaces it.
2. **Only entries from the current term** are committed by counting. The loop stops at the first entry from an older term. Older entries become committed **indirectly**: once an entry of the current term is committed, log matching makes everything before it committed too. That's why `becomeLeader` appends a no-op in the new term: it gives the leader something of its own to commit, which carries the older entries with it. `Bugs.COMMIT_OLD_TERMS` removes the rule.

With `advanceCommit` in place, `Node.java` is complete. Compile the folder (`javac -d out *.java`) and you can now run the earlier articles' tests: `java -cp out HarnessTests`, `java -cp out ElectionTests` and `java -cp out ReplicationTests` print exactly the outputs shown there, because the simulation is deterministic.

## A chaos test

To see what breaks, we need a test that breaks things. `Chaos.run` starts five nodes and four clients, each writing unique commands (`c2-471`) with a 400 ms timeout. Every 200 to 700 ms, a chaos loop does one random thing: crash a node (never more than two down, so a majority can exist), restart one, partition two nodes from three, or heal. After the run, it stops everything, heals the network, restarts every node, waits for a leader, lets the cluster settle, and checks three client-visible guarantees:

- all replicas applied **identical** command sequences;
- **no acknowledged write is missing** (and none was applied twice);
- the observer saw **no violation**.

```java
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.function.Consumer;

/** Random crashes and partitions while four clients write; then check what clients were promised. */
final class Chaos {
    record Report(long seed, int crashes, int partitions, int elections, int highestTerm,
                  int attempted, int acknowledged, int unknown, int committed, int unknownButCommitted,
                  boolean identical, int missing, int duplicated, List<String> violations) {

        boolean clean() {
            return identical && missing == 0 && duplicated == 0 && violations.isEmpty();
        }
    }

    static Report run(long seed, long durationMs) {
        return run(seed, durationMs, c -> {});
    }

    static Report run(long seed, long durationMs, Consumer<Cluster> setup) {
        Cluster c = new Cluster(5, seed);
        setup.accept(c);
        Set<String> acked = new HashSet<>(), unknown = new HashSet<>();
        int[] attempted = {0}, crashes = {0}, partitions = {0};
        boolean[] running = {true};

        for (int k = 0; k < 4; k++) {                    // four clients, each writing unique commands
            int client = k;
            Runnable[] next = new Runnable[1];
            next[0] = () -> {
                if (!running[0]) return;
                String cmd = "c" + client + "-" + attempted[0]++;
                c.submit(cmd, 400, r -> {
                    if (r.outcome() == Cluster.Outcome.OK) acked.add(cmd);
                    if (r.outcome() == Cluster.Outcome.UNKNOWN) unknown.add(cmd);
                    c.sim.after(1, next[0]);
                });
            };
            c.sim.after(1, next[0]);
        }

        Runnable[] chaos = new Runnable[1];              // every 200 to 700 ms, one random fault
        chaos[0] = () -> {
            if (!running[0]) return;
            List<Node> down = new ArrayList<>();
            for (Node node : c.nodes) if (!node.up) down.add(node);
            switch (c.sim.random.nextInt(4)) {
                case 0 -> {                              // crash a node, keeping a majority possible
                    Node victim = c.nodes[c.sim.random.nextInt(5)];
                    if (victim.up && down.size() < 2) {
                        victim.crash();
                        crashes[0]++;
                    }
                }
                case 1 -> {
                    if (!down.isEmpty()) down.get(c.sim.random.nextInt(down.size())).restart();
                }
                case 2 -> {                              // two nodes against three
                    List<Integer> ids = new ArrayList<>(List.of(0, 1, 2, 3, 4));
                    java.util.Collections.shuffle(ids, c.sim.random);
                    c.net.partition(new int[]{ids.get(0), ids.get(1)},
                            new int[]{ids.get(2), ids.get(3), ids.get(4)});
                    partitions[0]++;
                }
                default -> c.net.heal();
            }
            c.sim.after(200 + c.sim.random.nextInt(501), chaos[0]);
        };
        c.sim.after(200, chaos[0]);

        c.sim.runFor(durationMs);
        running[0] = false;                              // stop clients and chaos, then repair everything
        c.sim.runFor(500);                               // let in-flight requests finish
        c.net.heal();
        for (Node node : c.nodes) node.restart();
        c.waitForLeader(5000);
        c.sim.runFor(2000);

        List<String> reference = ((CommandList) c.nodes[0].stateMachine).commands;
        boolean identical = true;
        for (Node node : c.nodes) identical &= ((CommandList) node.stateMachine).commands.equals(reference);
        Map<String, Integer> counts = new HashMap<>();
        for (String cmd : reference) counts.merge(cmd, 1, Integer::sum);
        int missing = 0, duplicated = 0, unknownButCommitted = 0;
        for (String cmd : acked) if (!counts.containsKey(cmd)) missing++;
        for (int n : counts.values()) if (n > 1) duplicated++;
        for (String cmd : unknown) if (counts.containsKey(cmd)) unknownButCommitted++;
        return new Report(seed, crashes[0], partitions[0], c.observer.elections, c.highestTerm(),
                attempted[0], acked.size(), unknown.size(), reference.size(), unknownButCommitted,
                identical, missing, duplicated, c.observer.violations);
    }

    static String summary(Report r) {
        String first = r.violations().isEmpty() ? "" : "\n    first: " + r.violations().getFirst();
        return String.format("seed %d: %s, %d acknowledged writes missing, %d violations%s",
                r.seed(), r.identical() ? "replicas identical" : "replicas DIVERGED", r.missing(),
                r.violations().size(), first);
    }
}
```

The clients and the chaos loop are just events that reschedule themselves (`next[0]`, `chaos[0]` are the usual trick for a lambda that refers to itself). Unacknowledged writes are only counted, never checked for absence: their outcome is legitimately unknown. [Fault injection](info:fault-injection) takes this harness further.

## Breaking the rules that tests catch

```java
public class SafetyTests {
    public static void main(String[] args) {
        System.out.println("Correct Raft");
        for (long seed = 1; seed <= 3; seed++) System.out.println("  " + Chaos.summary(Chaos.run(seed, 10_000)));

        System.out.println("Bug: vote for any candidate (no election restriction)");
        Bugs.NO_ELECTION_RESTRICTION = true;
        for (long seed = 1; seed <= 3; seed++) System.out.println("  " + Chaos.summary(Chaos.run(seed, 10_000)));
        Bugs.reset();

        System.out.println("Bug: commit when two nodes have an entry (not a majority)");
        Bugs.COMMIT_WITH_TWO = true;
        for (long seed = 1; seed <= 3; seed++) System.out.println("  " + Chaos.summary(Chaos.run(seed, 10_000)));
        Bugs.reset();

        System.out.println("Bug: commit old-term entries by counting replicas (Figure 8)");
        Bugs.COMMIT_OLD_TERMS = true;
        int found = 0;
        for (long seed = 1; seed <= 10; seed++) if (!Chaos.run(seed, 10_000).clean()) found++;
        System.out.println("  10 seeds: " + found + " runs with a problem");
        Bugs.reset();

        System.out.println("Bug: forget the vote on restart");
        Bugs.FORGET_VOTE_ON_RESTART = true;
        found = 0;
        for (long seed = 1; seed <= 10; seed++) if (!Chaos.run(seed, 10_000).clean()) found++;
        System.out.println("  10 seeds: " + found + " runs with a problem");
        Bugs.reset();
    }
}
```

Each run is 10 seconds of simulated time and takes a few tens of milliseconds of real time; the whole program finishes in under a second. Run it with `java -cp out SafetyTests` (put `Chaos` in `Chaos.java`). The output for the first three groups:

```
Correct Raft
  seed 1: replicas identical, 0 acknowledged writes missing, 0 violations
  seed 2: replicas identical, 0 acknowledged writes missing, 0 violations
  seed 3: replicas identical, 0 acknowledged writes missing, 0 violations
Bug: vote for any candidate (no election restriction)
  seed 1: replicas DIVERGED, 431 acknowledged writes missing, 1724 violations
    first: STATE MACHINE SAFETY: index 1768 applied as '17/c2-1795' and '21/'
  seed 2: replicas DIVERGED, 263 acknowledged writes missing, 1837 violations
    first: STATE MACHINE SAFETY: index 486 applied as '1/c1-484' and '3/'
  seed 3: replicas DIVERGED, 319 acknowledged writes missing, 1833 violations
    first: STATE MACHINE SAFETY: index 1332 applied as '1/c1-1330' and '4/'
Bug: commit when two nodes have an entry (not a majority)
  seed 1: replicas identical, 0 acknowledged writes missing, 0 violations
  seed 2: replicas DIVERGED, 1675 acknowledged writes missing, 5973 violations
    first: STATE MACHINE SAFETY: index 340 applied as '1/c1-338' and '3/'
  seed 3: replicas DIVERGED, 1349 acknowledged writes missing, 5920 violations
    first: STATE MACHINE SAFETY: index 441 applied as '1/c1-439' and '2/'
```

**The correct implementation** survives every seed: identical replicas, nothing lost, no violations.

**Without the election restriction**, a node missing committed entries can become leader, and its log then overwrites them on everyone else. Hundreds of acknowledged writes vanished in every run, and the observer's first message says exactly where: a node applied a client's command at index 1768, and later another node applied a leader's no-op at the same index.

**Committing with two nodes** lets a leader acknowledge a write that a later majority has never seen. In two of three runs, over a thousand acknowledged writes disappeared. In seed 1, nothing went wrong: the faults just never hit the window. **Even a broken algorithm can pass a run.** One green run proves very little.

## The bugs the test doesn't find

The last two lines of output:

```
Bug: commit old-term entries by counting replicas (Figure 8)
  10 seeds: 0 runs with a problem
Bug: forget the vote on restart
  10 seeds: 0 runs with a problem
```

Both are real bugs, both described in the Raft paper, and twenty chaos runs found nothing. Each needs an exact interleaving: a leader crashing at precisely the wrong moment with a particular log shape, or a node restarting in the middle of one particular election. Random fault injection rarely produces them. In [fault injection](info:fault-injection) we'll run a thousand seeds and see whether more volume helps.

This is the most important lesson of the Raft deep dives: **a passing test suite doesn't prove a distributed algorithm correct.** Random testing finds blatant bugs within seconds and can miss subtle ones forever.

## Making the rare bug happen: Figure 8

When you know the dangerous interleaving, you can build it by hand. Figure 8 of the Raft paper shows how an entry from an old term can be on a majority and still be overwritten. With five nodes S1 to S5 (ids 0 to 4 in our code):

![Figure 8: an entry from term 2 reaches a majority, then is overwritten by an entry from term 3](raft-safety-figure-8.svg)

1. **(a)** S1 leads term 2 and replicates entry `A` (index 2, term 2) to S2 only.
2. **(b)** S1 crashes. S5 wins term 3 with votes from S3 and S4, appends `B` at index 2 (term 3), replicates it nowhere, and crashes.
3. **(c)** S1 restarts and wins term 4. It replicates `A`, which now sits on a majority. **Is `A` committed?**
4. **(d)** S1 crashes. S5 restarts. Its last entry has term 3, newer than `A`'s term 2, so S2, S3 and S4 all vote for it. It wins term 5, and its log overwrites index 2 with `B` everywhere.

If S1 had treated "on a majority" as "committed" in step (c), a client could have been told `A` succeeded, and step (d) would then lose it. The current-term rule says no: `A` is from term 2, S1 is in term 4, so `A` isn't committed by counting.

To build this, the test turns off timers (an election timeout of a million milliseconds, so elections happen only when we call `startElection`), turns off the no-op (as in the paper's figure), and drives each step with partitions, crashes and forced elections:

```java
import java.util.stream.Collectors;

/** Raft paper, Figure 8, built step by step. Nodes S1..S5 are ids 0..4. */
public class Figure8 {
    public static void main(String[] args) {
        System.out.println("rule ON:");
        run(false);
        System.out.println("rule REMOVED (COMMIT_OLD_TERMS):");
        run(true);
    }

    static void run(boolean bug) {
        Bugs.COMMIT_OLD_TERMS = bug;
        Cluster c = new Cluster(5, 1);
        for (Node node : c.nodes) {
            node.electionMin = node.electionMax = 1_000_000;   // no surprise elections: we drive them
            node.appendNoOp = false;                            // as in the paper's figure
            node.resetElectionTimer();
        }
        Node s1 = c.nodes[0], s2 = c.nodes[1], s5 = c.nodes[4];

        elect(c, s1);                                           // term 1: x is committed everywhere
        s1.propose("x");
        c.sim.runFor(100);

        elect(c, s1);                                           // (a) S1 leads term 2 ...
        c.net.partition(new int[]{0, 1}, new int[]{2, 3, 4});
        s1.propose("A");                                        // ... and A reaches S2 only
        c.sim.runFor(100);

        s1.crash();                                             // (b) S5 wins term 3 with S3, S4
        c.net.partition(new int[]{0, 1}, new int[]{2, 3, 4});
        elect(c, s5);
        c.net.partition(new int[]{4}, new int[]{0, 1, 2, 3});
        s5.propose("B");                                        // B stays on S5
        c.sim.runFor(100);
        s5.crash();

        s1.restart();                                           // (c) S1 leads term 4, spreads A
        elect(c, s1);
        c.sim.runFor(100);
        System.out.println("  (c) S1 leads term " + s1.currentTerm + ", A is on "
                + holders(c, 2, "A") + " nodes, S1's commitIndex = " + s1.commitIndex);

        s1.crash();                                             // (d) S5 returns and wins term 5
        s5.restart();
        c.net.heal();
        elect(c, s5);
        s5.propose("C");
        c.sim.runFor(100);
        System.out.println("  (d) S5 leads term " + s5.currentTerm + ", S2's log: " + show(s2)
                + ", violations: " + c.observer.violations.size());
        c.observer.violations.forEach(v -> System.out.println("      " + v));
        Bugs.reset();
    }

    static void elect(Cluster c, Node node) {
        int attempts = 0;
        do {
            node.startElection();                               // retries if a vote was refused
            c.sim.runFor(20);
        } while (node.role != Role.LEADER && ++attempts < 5);
    }

    static int holders(Cluster c, int index, String cmd) {
        int count = 0;
        for (Node node : c.nodes) {
            if (node.lastIndex() >= index && node.log.get(index).cmd().equals(cmd)) count++;
        }
        return count;
    }

    static String show(Node node) {
        return node.log.subList(1, node.log.size()).stream()
                .map(e -> e.cmd() + "(" + e.term() + ")").collect(Collectors.joining(" "));
    }
}
```

```
rule ON:
  (c) S1 leads term 4, A is on 4 nodes, S1's commitIndex = 0
  (d) S5 leads term 5, S2's log: x(1) B(3) C(5), violations: 0
rule REMOVED (COMMIT_OLD_TERMS):
  (c) S1 leads term 4, A is on 4 nodes, S1's commitIndex = 2
  (d) S5 leads term 5, S2's log: x(1) B(3) C(5), violations: 1
      STATE MACHINE SAFETY: index 2 applied as '2/A' and '3/B'
```

With the rule on, S1's commit index stays at 0 in step (c): it restarted, forgot its commit index, and the rule forbids committing anything until it has an entry of its own term on a majority. `A` is never applied, so replacing it with `B` in step (d) harms nobody.

With the rule removed, S1 commits `A` by counting, applies it, and could have acknowledged it to a client. In step (d) it's replaced, and the observer catches index 2 being applied as two different commands. A constructed test found in milliseconds what twenty random runs missed.

## The safety argument, and what showed each rule

| Rule | What it prevents | How we saw it |
|---|---|---|
| One vote per term, majority to win | Two leaders in one term | Observer's election check (the forgotten-vote variant needs a constructed test, see [persistence and snapshots](info:persistence-snapshots)) |
| Election restriction | A leader missing committed entries | Random chaos, within seconds |
| Majority commit | Acknowledged writes on a minority | Random chaos, two of three seeds |
| Current-term commit rule | Figure 8: an "on a majority" entry overwritten | Only a constructed scenario |
| Truncate only on conflict | Old messages deleting committed entries | A constructed duplicate ([log replication](info:log-replication)) |

Together these give Raft's guarantee, state machine safety: no two nodes ever apply different commands at the same index. The paper proves it; for the real thing, the authors also wrote a TLA+ specification, which a model checker can explore exhaustively for small clusters. That's the tool for interleavings too rare for any random test.

## Summary

- A leader commits an entry once a majority stores it, counting only entries from its own term; the no-op lets older entries commit promptly.
- A chaos test with an observer and an "acknowledged means durable" check caught the missing election restriction and the broken majority within seconds.
- The same test found nothing for the Figure 8 bug and the forgotten vote: random testing misses bugs that need exact interleavings.
- When you know the dangerous interleaving, construct it as a deterministic test; beyond that, use model checking.
- Even a broken algorithm can pass a run. Report what your tests could and couldn't detect.
