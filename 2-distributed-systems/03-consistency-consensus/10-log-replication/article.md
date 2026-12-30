deep: true

---

# Log replication

This is a deep dive: it adds log replication to the Raft node from [leader election](info:leader-election). You can skip it and continue with [the log abstraction](info:log-abstraction).

When two people push to the same Git branch, Git refuses a push that doesn't fast-forward and makes you reconcile first. A Raft leader and its followers do a stricter, automatic version of that. Before appending, a follower checks that its log matches the leader's at the entry just before the new ones. If not, the leader backs up and resends from an earlier point, until the logs agree. That **consistency check** is what keeps logs from silently drifting apart.

## The leader's side

A client command arrives at the leader through `propose`:

```java
    /** Leader only: appends a client command. Returns its index, or -1 if not the leader. */
    int propose(String cmd) {
        if (!up || role != Role.LEADER) return -1;
        log.add(new Entry(currentTerm, cmd));
        for (int p = 0; p < n; p++) {
            if (p != id && !inFlight[p]) sendAppend(p);      // idle followers get it at once
        }
        return lastIndex();
    }

    void broadcastAppend() {
        for (int p = 0; p < n; p++) {
            if (p != id) sendAppend(p);
        }
    }

    void sendAppend(int p) {
        inFlight[p] = true;
        int prev = nextIndex[p] - 1;
        int to = Math.min(log.size(), nextIndex[p] + MAX_BATCH);
        List<Entry> entries = List.copyOf(log.subList(nextIndex[p], to));   // a copy, not a live view
        net.send(id, p, new AppendEntries(currentTerm, id, prev, log.get(prev).term(), entries, commitIndex));
    }
```

For each follower `p`, the leader keeps `nextIndex[p]`, the next entry to send (it starts just past the leader's own log, an optimistic guess), and `matchIndex[p]`, the highest entry known to be stored there (it starts at 0).

Each `AppendEntries` carries:

- the entries from `nextIndex[p]` on, at most 100, so a far-behind follower doesn't receive one giant message that delays heartbeats;
- `prevIndex` and `prevTerm`: the index and term of the entry just **before** them, for the consistency check;
- the leader's `commitIndex`, so followers learn what's committed.

`List.copyOf(log.subList(...))` matters even in a single-threaded simulation. `subList` returns a **view** of the log, not a copy. The message sits in the event queue for a few milliseconds while the leader keeps appending, and reading a view of a list that has been modified since throws `ConcurrentModificationException`. With threads, it would be worse: a silently corrupted message.

`inFlight[p]` limits each follower to one outstanding `AppendEntries` at a time, apart from heartbeats. Our first version sent a new message to every follower on every proposal, and each success reply triggered another send. Under four busy clients the number of messages in flight kept growing; that, together with the election-timer events, was the 5.4-million-event run mentioned in [leader election](info:leader-election). With the flag, a proposal goes out at once to idle followers, and busy ones receive it, batched with others, when their reply comes back.

## The follower's side

This is the full `onAppendEntries`. It replaces the short placeholder from [leader election](info:leader-election), whose first lines it repeats.

```java
    void onAppendEntries(int from, AppendEntries a) {
        if (a.term() < currentTerm) {                                    // a stale leader: reject
            net.send(id, from, new AppendReply(currentTerm, false, 0, 0));
            return;
        }
        becomeFollower(a.term());                                        // a current leader exists
        resetElectionTimer();
        if (a.prevIndex() > lastIndex()) {                               // I'm missing entries
            net.send(id, from, new AppendReply(currentTerm, false, 0, lastIndex() + 1));
            return;
        }
        if (log.get(a.prevIndex()).term() != a.prevTerm()) {             // the consistency check fails
            int conflictTerm = log.get(a.prevIndex()).term();
            int first = a.prevIndex();
            while (first > 1 && log.get(first - 1).term() == conflictTerm) first--;
            net.send(id, from, new AppendReply(currentTerm, false, 0, first));
            return;
        }
        for (int i = 0; i < a.entries().size(); i++) {
            int index = a.prevIndex() + 1 + i;
            Entry e = a.entries().get(i);
            if (index <= lastIndex()) {
                if (log.get(index).term() == e.term()) continue;         // already have it: keep it
                truncateFrom(index);                                     // real conflict: cut here
            }
            log.add(e);
        }
        int lastNew = a.prevIndex() + a.entries().size();
        if (Bugs.TRUNCATE_ON_EVERY_APPEND) truncateFrom(lastNew + 1);
        if (a.leaderCommit() > commitIndex) {
            commitIndex = Math.max(commitIndex, Math.min(a.leaderCommit(), lastNew));
            applyCommitted();
        }
        net.send(id, from, new AppendReply(currentTerm, true, lastNew, 0));
    }

    private void truncateFrom(int index) {
        while (log.size() > index) log.removeLast();
    }
```

After the term check from [leader election](info:leader-election), there are three steps.

**1. The consistency check.** If the follower has no entry at `prevIndex`, or has one with a different term, it refuses. If it accepts, then the entry at `prevIndex` is identical on both sides, and by induction (every earlier `AppendEntries` passed the same check) so is everything before it. This is the **log matching property**.

**2. Append, deleting only real conflicts.** For each new entry:

- If the follower already has an entry with the **same index and term**, it keeps it. Same index and term means same command.
- If it has an entry at that index with a **different term**, that entry and everything after it came from a deposed leader. Delete them all.
- Otherwise, append.

**Never delete an entry that matches.** A delayed or duplicated `AppendEntries` may carry fewer entries than the follower already has. A follower that truncated its log to the end of every message would delete entries, possibly committed ones, when an old message arrives late. We'll measure that below.

**3. Advance the commit index**, to the leader's commit index but no further than the last entry this message verified. The `Math.max` keeps a late message with a smaller range from moving the commit index backwards.

The reply carries `matchIndex` (the last entry now known to match) on success, and a **conflict hint** on failure: the follower's log length plus one if it's simply missing entries, or the first index of the conflicting term if it has a wrong entry.

`log.removeLast()` (a `List` method since Java 21) removes the last element in constant time. It also avoids a classic trap: on a `List<Integer>`, `remove(5)` removes the element at index 5, while `remove(Integer.valueOf(5))` removes the first element equal to 5. In a log, picking the wrong one silently corrupts history.

## Back on the leader

```java
    void onAppendReply(int from, AppendReply r) {
        if (r.term() > currentTerm) {
            becomeFollower(r.term());
            return;
        }
        if (role != Role.LEADER || r.term() != currentTerm) return;      // stale reply: ignore
        inFlight[from] = false;
        if (r.success()) {
            matchIndex[from] = Math.max(matchIndex[from], r.matchIndex());
            nextIndex[from] = matchIndex[from] + 1;
            advanceCommit();
            if (nextIndex[from] <= lastIndex()) sendAppend(from);        // more to send
        } else {
            int next = Bugs.SLOW_REPAIR ? nextIndex[from] - 1 : Math.min(nextIndex[from], r.conflictIndex());
            nextIndex[from] = Math.max(next, matchIndex[from] + 1);
            sendAppend(from);                                            // retry at once
        }
    }
```

Replies are ignored unless they belong to the leader's current term: a reply to a request sent before the leader stepped down and came back, or before it was re-elected in a later term, says nothing about the current state.

On success, the leader records how far the follower matches, tries to advance its commit index (the rule is the subject of [Raft safety](info:raft-safety)), and sends more if there's more. `Math.max` protects against replies arriving out of order.

On failure, it moves `nextIndex` back and retries **immediately** instead of waiting 50 ms for the next heartbeat. With the conflict hint, it jumps straight to where the follower's log might match; with `Bugs.SLOW_REPAIR`, it steps back one entry per round trip, as in the basic algorithm. It never goes below `matchIndex + 1`, which is already known to match.

## Applying committed entries

```java
    void applyCommitted() {
        while (lastApplied < Math.min(commitIndex, lastIndex())) {
            lastApplied++;
            Entry e = log.get(lastApplied);
            observer.applied(id, lastApplied, e);
            if (!e.cmd().isEmpty()) {                                    // "" is a leader's no-op
                results.put(lastApplied, stateMachine.apply(e.cmd()));
            }
        }
    }

    /** For clients: 1 = our entry is applied; -1 = it was overwritten, so never committed; 0 = not yet. */
    int status(int index, int term) {
        if (!up) return 0;
        if (index > lastIndex() || log.get(index).term() != term) return -1;
        return lastApplied >= index ? 1 : 0;
    }
```

Each node applies committed entries **in order**, exactly once per incarnation, and reports each one to the observer, which checks state machine safety. An empty command is a leader's no-op: it's part of the log, so the observer sees it, but there's nothing to apply. `results` keeps what `apply` returned, so a waiting client can collect it.

After a crash, `lastApplied` and the state machine start from zero and the log is replayed as the commit index is relearned, so applying an entry "again" after a restart never double-counts: it's applied once to a fresh state machine.

`status` is what clients poll. If the entry at our index still has our term, it's our entry: the term identifies the leader that created it, and a leader never puts two different entries at one index. If the term is different, or the log is now shorter, a later leader replaced our entry, so it was **never committed** (a committed entry is never replaced; that's the whole point of [Raft safety](info:raft-safety)), and retrying is safe.

## Testing it

`ReplicationTests` runs five experiments. The code is longer, so here are the key parts; the first test writes through a five-node cluster, kills the leader, keeps writing, and restarts the old leader:

```java
    static void writesAndCatchUp() {
        Cluster c = new Cluster(5, 1);
        c.waitForLeader(3000);
        long start = c.sim.now();
        int ok = 0;
        for (int i = 0; i < 200; i++) if (c.submitAndWait("set k" + i + " v" + i, 1000).outcome() == Cluster.Outcome.OK) ok++;
        long took = c.sim.now() - start;
        c.sim.runFor(100);
        System.out.println(ok + "/200 acknowledged in " + took + " simulated ms; logs identical: " + identical(c)
                + " (" + commands(c.nodes[0]).size() + " commands)");

        Node old = c.leader();
        old.crash();
        c.waitForLeader(3000);
        ok = 0;
        for (int i = 200; i < 300; i++) if (c.submitAndWait("set k" + i + " v" + i, 1000).outcome() == Cluster.Outcome.OK) ok++;
        System.out.println("leader " + old.id + " crashed; " + ok + "/100 acknowledged by node " + c.leader().id);
        long restarted = c.sim.now();
        old.restart();
        c.sim.runUntil(() -> old.lastApplied == c.leader().lastApplied, 2000);
        System.out.println("old leader caught up in " + (c.sim.now() - restarted) + " ms; logs identical: "
                + identical(c) + " (" + commands(old).size() + " commands)");
    }
```

```
200/200 acknowledged in 813 simulated ms; logs identical: true (200 commands)
leader 0 crashed; 100/100 acknowledged by node 4
old leader caught up in 23 ms; logs identical: true (300 commands)
```

About 4 ms of simulated time per sequential write: a round trip to the followers (1 to 3 ms each way) plus the client's polling. With four of five nodes up, every write still committed. The old leader came back, was repaired by the new leader, and all five state machines ended with the same 300 commands.

### The partitioned leader

Next, the scenario from [CAP and PACELC](info:cap-pacelc): cut the leader and one follower off from the other three, write to the old leader, keep writing on the majority side, then heal.

```
partition: old leader 0 + node 1 cut off from [2, 3, 4]
  write to the old leader: in its log true, committed after 1.2 s false
  majority elected node 3 (term 3), committed 20/20 writes
  healed: old leader is FOLLOWER in term 3; lost-write survived false; replicas identical true (40 commands)
```

The old leader accepted `lost-write` into its own log but could never commit it. When the partition healed, the first `AppendEntries` from term 3 made it step down, and the consistency check found its extra entry and replaced it with the new leader's. The write had never been acknowledged, so dropping it is correct.

### Repairing a conflicting suffix

On a three-node cluster we isolate the leader after three writes, propose two more entries on it (which it can't commit), let the other two elect a new leader in term 2 and commit three writes, then heal. Here are the terms of each log entry before and after:

```
before heal: leader 2 terms 11112222, old leader 0 terms 111111
after heal:  leader 2 terms 11112222, old leader 0 terms 11112222
```

![The consistency check finds where the logs agree, deletes the old leader's uncommitted entries, and appends the new leader's](log-replication-repair.svg)

### The conflict hint

A follower is down while 500 entries are written, and then the leader changes, so the new leader starts with `nextIndex` far beyond the follower's log. We restart the follower and measure the repair:

```
conflict hint ON:  repaired a gap of 502 entries in 33 ms, 15 messages
conflict hint OFF: repaired a gap of 502 entries in 444 ms, 1145 messages
```

Stepping back one entry per round trip costs about 500 round trips; the hint finds the right place in one, and the rest is five batches of 100. In a real network with 1 ms round trips that's the difference between a node rejoining instantly and taking seconds; across regions, minutes.

The leader change matters for this benchmark. If the same leader stays in charge, its `nextIndex` for the crashed follower never advanced, so it already points at the right place, and the hint has nothing to fix. A benchmark has to create the situation the optimization exists for.

### A late duplicate

Finally, a follower that already has ten committed writes (plus the no-op) receives a delayed `AppendEntries` from the same leader, carrying only the first three entries:

```java
        AppendEntries old = new AppendEntries(leader.currentTerm, leader.id, 0, 0,
                List.copyOf(leader.log.subList(1, 4)), 0);
        int before = follower.lastIndex();
        follower.receive(leader.id, old);
```

```
truncate only on conflict:  follower's last index 11 -> 11 (commitIndex 11)
truncate on every message: follower's last index 11 -> 3 (commitIndex 11)
```

With `Bugs.TRUNCATE_ON_EVERY_APPEND`, one old message deleted eight committed entries; the follower's commit index now points past the end of its log. Networks do duplicate and reorder messages, so this bug isn't theoretical.

### The whole program

Here is `ReplicationTests.java` with all five experiments and the two helpers, `commands` and `identical`, used above. Run it with `java -cp out ReplicationTests` once the node is complete, after [Raft safety](info:raft-safety):

```java
import java.util.List;

public class ReplicationTests {
    public static void main(String[] args) {
        writesAndCatchUp();
        partitionedLeader();
        conflictRepair();
        repairSpeed(false);
        repairSpeed(true);
        staleDuplicate(false);
        staleDuplicate(true);
    }

    static List<String> commands(Node node) {
        return ((CommandList) node.stateMachine).commands;
    }

    static boolean identical(Cluster c) {
        for (Node node : c.nodes) if (!commands(node).equals(commands(c.nodes[0]))) return false;
        return true;
    }

    static void writesAndCatchUp() {
        Cluster c = new Cluster(5, 1);
        c.waitForLeader(3000);
        long start = c.sim.now();
        int ok = 0;
        for (int i = 0; i < 200; i++) if (c.submitAndWait("set k" + i + " v" + i, 1000).outcome() == Cluster.Outcome.OK) ok++;
        long took = c.sim.now() - start;
        c.sim.runFor(100);
        System.out.println(ok + "/200 acknowledged in " + took + " simulated ms; logs identical: " + identical(c)
                + " (" + commands(c.nodes[0]).size() + " commands)");

        Node old = c.leader();
        old.crash();
        c.waitForLeader(3000);
        ok = 0;
        for (int i = 200; i < 300; i++) if (c.submitAndWait("set k" + i + " v" + i, 1000).outcome() == Cluster.Outcome.OK) ok++;
        System.out.println("leader " + old.id + " crashed; " + ok + "/100 acknowledged by node " + c.leader().id);
        long restarted = c.sim.now();
        old.restart();
        c.sim.runUntil(() -> old.lastApplied == c.leader().lastApplied, 2000);
        System.out.println("old leader caught up in " + (c.sim.now() - restarted) + " ms; logs identical: "
                + identical(c) + " (" + commands(old).size() + " commands)");
    }

    static String terms(Node node) {
        StringBuilder sb = new StringBuilder();
        for (int i = 1; i < node.log.size(); i++) sb.append(node.log.get(i).term());
        return sb.toString();
    }

    static void conflictRepair() {
        Cluster c = new Cluster(3, 2);
        c.waitForLeader(3000);
        for (int i = 0; i < 3; i++) c.submitAndWait("a" + i, 1000);
        Node old = c.leader();
        int other1 = (old.id + 1) % 3, other2 = (old.id + 2) % 3;
        c.net.partition(new int[]{old.id}, new int[]{other1, other2});
        old.propose("x1");
        old.propose("x2");                                  // the old leader can't commit these
        c.waitForLeader(3000);
        c.sim.runUntil(() -> c.leader() != null && c.leader() != old, 3000);
        for (int i = 0; i < 3; i++) c.submitAndWait("b" + i, 1000);
        Node leader = c.leader();
        System.out.println("before heal: leader " + leader.id + " terms " + terms(leader)
                + ", old leader " + old.id + " terms " + terms(old));
        c.net.heal();
        c.sim.runFor(200);
        System.out.println("after heal:  leader " + leader.id + " terms " + terms(leader)
                + ", old leader " + old.id + " terms " + terms(old));
    }

    static void repairSpeed(boolean slow) {
        Bugs.SLOW_REPAIR = slow;
        Cluster c = new Cluster(5, 3);
        c.waitForLeader(3000);
        Node lagging = c.nodes[(c.leader().id + 1) % 5];
        lagging.crash();
        for (int i = 0; i < 500; i++) c.submitAndWait("w" + i, 1000);
        c.leader().crash();                                 // force a leader change
        c.waitForLeader(3000);
        c.sim.runFor(100);
        Node leader = c.leader();
        lagging.restart();
        int gap = leader.lastIndex() - lagging.lastIndex();
        long start = c.sim.now(), sent = c.net.sent;
        c.sim.runUntil(() -> lagging.lastIndex() == leader.lastIndex(), 10_000);
        System.out.println((slow ? "conflict hint OFF: " : "conflict hint ON:  ") + "repaired a gap of "
                + gap + " entries in " + (c.sim.now() - start) + " ms, "
                + (c.net.sent - sent) + " messages");
        Bugs.reset();
    }

    static void staleDuplicate(boolean bug) {
        Bugs.TRUNCATE_ON_EVERY_APPEND = bug;
        Cluster c = new Cluster(5, 4);
        c.waitForLeader(3000);
        for (int i = 0; i < 10; i++) c.submitAndWait("w" + i, 1000);
        c.sim.runFor(100);
        Node leader = c.leader();
        Node follower = c.nodes[(leader.id + 1) % 5];
        // An old AppendEntries from this same leader, carrying only the first 3 entries, arrives late.
        AppendEntries old = new AppendEntries(leader.currentTerm, leader.id, 0, 0,
                List.copyOf(leader.log.subList(1, 4)), 0);
        int before = follower.lastIndex();
        follower.receive(leader.id, old);
        System.out.println((bug ? "truncate on every message: " : "truncate only on conflict:  ")
                + "follower's last index " + before + " -> " + follower.lastIndex()
                + " (commitIndex " + follower.commitIndex + ")");
        Bugs.reset();
    }

    static void partitionedLeader() {
        Cluster c = new Cluster(5, 4);
        c.waitForLeader(3000);
        for (int i = 0; i < 20; i++) c.submitAndWait("w" + i, 1000);
        Node old = c.leader();
        int buddy = (old.id + 1) % 5;
        int[] majority = new int[3];
        for (int i = 0, k = 0; i < 5; i++) if (i != old.id && i != buddy) majority[k++] = i;
        c.net.partition(new int[]{old.id, buddy}, majority);
        System.out.println("partition: old leader " + old.id + " + node " + buddy + " cut off from "
                + java.util.Arrays.toString(majority));
        int index = old.propose("lost-write");
        int term = old.currentTerm;
        c.sim.runFor(1200);
        System.out.println("  write to the old leader: in its log " + (old.log.size() > index)
                + ", committed after 1.2 s " + (old.status(index, term) == 1));
        Node next = c.leader();
        int ok = 0;
        for (int i = 0; i < 20; i++) if (c.submitAndWait("m" + i, 1000).outcome() == Cluster.Outcome.OK) ok++;
        System.out.println("  majority elected node " + next.id + " (term " + next.currentTerm + "), committed "
                + ok + "/20 writes");
        c.net.heal();
        c.sim.runFor(1000);
        List<String> mine = ((CommandList) old.stateMachine).commands;
        boolean identical = true;
        for (Node node : c.nodes) identical &= ((CommandList) node.stateMachine).commands.equals(mine);
        System.out.println("  healed: old leader is " + old.role + " in term " + old.currentTerm
                + "; lost-write survived " + mine.contains("lost-write") + "; replicas identical " + identical
                + " (" + mine.size() + " commands)");
    }
}
```

## What goes wrong

- **Truncating on every message** instead of only on a real conflict.
- **Forgetting the dummy entry at index 0**: off-by-one errors when `prevIndex` is 0.
- **Sending a follower's whole backlog in one message**, which stalls heartbeats.
- **Acting on stale replies** after a change of term.
- **Putting a live `subList` view in a message.**
- **Letting a late message move the commit index backwards.**

## Summary

- The leader sends each follower the entries from `nextIndex`, with the index and term of the entry before them.
- The consistency check refuses entries that don't follow a matching entry; by induction, matching logs stay matching.
- Followers delete entries only on a real conflict (same index, different term), never because a message is shorter.
- On a refusal, the leader backs up and retries at once; the follower's conflict hint turns hundreds of round trips into one.
- Entries are applied in order once committed; a client whose entry was replaced knows it was never committed.
