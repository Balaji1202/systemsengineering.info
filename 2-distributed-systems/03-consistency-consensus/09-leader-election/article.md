deep: true

---

# Leader election

This is a deep dive: it builds the election half of Raft on the [test harness](info:raft-harness), following [the Raft overview](info:raft). You can skip it and continue with [the log abstraction](info:log-abstraction).

Many systems need one leader among several processes: one scheduler that runs the nightly job, one node that accepts writes. A simple way to pick it is a lock with a heartbeat and a timeout. Raft's election is that idea made rigorous: **terms** so that stale leaders lose, **majority votes** so that a term has at most one winner, and **randomized timeouts** so that the group settles quickly.

All the code in this article goes into `Node.java`, where the skeleton from [the harness](info:raft-harness) has the comment `// ... elections, replication and commit`. Keep the comment for now: the next two articles add more methods there.

## The election timer

Every follower and candidate has an election deadline. Hearing from the leader, or granting a vote, pushes the deadline out by a fresh random timeout. If the deadline passes, the node stands for election.

The obvious implementation schedules a new event every time the timer is reset. Our first version did that, and also sent a message on every client write. One 10-second chaos run then processed **5.4 million events**, with up to 134,836 waiting in the queue, and took 4.4 seconds instead of 0.15. Followers hear from the leader hundreds of times a second, and each reset left a dead event in the queue. So each node keeps **one** live alarm. When it rings early because the deadline moved, it goes back to sleep until the new deadline:

```java
    void resetElectionTimer() {
        electionDeadline = sim.now() + electionMin + sim.random.nextInt(electionMax - electionMin + 1);
        if (electionDeadline < alarmAt) armAlarm();          // no alarm, or it would ring too late
    }

    /** One live alarm per node. If it rings before the deadline (the timer was reset), it sleeps again. */
    private void armAlarm() {
        int alarm = ++alarmId;                               // any older alarm is now void
        alarmAt = electionDeadline;
        sim.after(alarmAt - sim.now(), () -> {
            if (alarm != alarmId) return;                    // replaced, or the node crashed
            alarmAt = Long.MAX_VALUE;
            if (sim.now() < electionDeadline) armAlarm();    // reset meanwhile: sleep again
            else if (role != Role.LEADER) startElection();   // expired: stand for election
        });
    }
```

`alarmId` voids older alarms: arming a new one, or crashing, increments it. A new alarm is armed only when the new deadline is *earlier* than the pending one; otherwise the pending one will ring first, see that it's early, and sleep again.

## Standing for election

```java
    void startElection() {
        role = Role.CANDIDATE;
        currentTerm++;                           // a new term
        votedFor = id;                           // vote for myself
        votes.clear();
        votes.add(id);
        resetElectionTimer();                    // if this election fails, try again later
        RequestVote rv = new RequestVote(currentTerm, id, lastIndex(), lastTerm());
        for (int p = 0; p < n; p++) {
            if (p != id) net.send(id, p, rv);
        }
    }
```

A candidate increments its term, votes for itself, starts a new timer (in case this election fails), and asks everyone else. The `RequestVote` carries its last log index and term, which voters need for the election restriction.

## Granting a vote

```java
    void onRequestVote(int from, RequestVote rv) {
        if (rv.term() > currentTerm) becomeFollower(rv.term());     // I'm out of date
        boolean granted = false;
        if (rv.term() == currentTerm) {
            boolean upToDate = rv.lastTerm() > lastTerm()
                    || (rv.lastTerm() == lastTerm() && rv.lastIndex() >= lastIndex());
            if (Bugs.NO_ELECTION_RESTRICTION) upToDate = true;
            if ((votedFor == -1 || votedFor == rv.candidate()) && upToDate) {
                votedFor = rv.candidate();
                granted = true;
                resetElectionTimer();            // a viable candidate exists: don't compete
            }
        }
        net.send(id, from, new Vote(currentTerm, granted));
    }
```

Three conditions, exactly as in Figure 2 of the paper:

1. **The term isn't stale.** A request from an older term gets `granted = false` and the voter's current term, which tells the candidate it's out of date. A request from a newer term first makes the voter adopt that term, and clears its vote.
2. **One vote per term.** `votedFor` is either nobody or this same candidate (a duplicated request may arrive twice).
3. **The candidate's log is at least as up to date as mine.** A higher last term wins; with equal last terms, the longer log wins. This rule is what keeps a node that's missing committed entries from becoming leader; [Raft safety](info:raft-safety) shows what happens without it.

Granting a vote resets the timer: a viable candidate exists, so don't compete with it.

## Counting votes

```java
    void onVote(int from, Vote v) {
        if (v.term() > currentTerm) {
            becomeFollower(v.term());
            return;
        }
        if (role != Role.CANDIDATE || v.term() != currentTerm || !v.granted()) return;   // stale or refused
        votes.add(from);                         // a set: a duplicated vote counts once
        if (votes.size() > n / 2) becomeLeader();
    }
```

The guard line is where most broken implementations go wrong. A vote that arrives late, from an election this node has since abandoned for a newer term, must not count. Without `v.term() != currentTerm`, a candidate could combine votes from two different elections and become a leader no majority chose. Counting voters in a **set** (not an `int`) also makes a duplicated `Vote` message harmless.

## Stepping down and taking over

```java
    void becomeFollower(int term) {
        if (term > currentTerm) {
            currentTerm = term;
            votedFor = -1;                       // new term: no vote cast yet
        }
        if (role == Role.LEADER) resetElectionTimer();   // leaders run no election timer
        role = Role.FOLLOWER;
    }

    void becomeLeader() {
        role = Role.LEADER;
        observer.leader(currentTerm, id);
        nextIndex = new int[n];
        matchIndex = new int[n];
        inFlight = new boolean[n];
        Arrays.fill(nextIndex, lastIndex() + 1);
        if (appendNoOp) log.add(new Entry(currentTerm, ""));
        heartbeat(currentTerm, incarnation);
    }

    private void heartbeat(int term, int inc) {
        if (!up || incarnation != inc || role != Role.LEADER || currentTerm != term) return;
        broadcastAppend();
        sim.after(HEARTBEAT_MS, () -> heartbeat(term, inc));
    }
```

`becomeFollower` is the fencing from [process pauses and fencing](info:process-pauses-fencing) in four lines: any message with a higher term demotes the receiver, whatever it believed. Leaders don't run an election timer, so a leader that steps down starts one.

`becomeLeader` initializes the per-follower replication state, appends the **no-op** entry whose purpose [Raft safety](info:raft-safety) explains, and starts heartbeats. The heartbeat loop stops by itself when the node crashes, loses leadership, or moves to another term.

A heartbeat is an `AppendEntries`, whose full handler comes in [log replication](info:log-replication). For elections, only its first lines matter: reject a stale leader, otherwise accept that a leader exists for this term, step down if we were a candidate, and reset the timer:

```java
    void onAppendEntries(int from, AppendEntries a) {
        if (a.term() < currentTerm) {                                    // a stale leader: reject
            net.send(id, from, new AppendReply(currentTerm, false, 0, 0));
            return;
        }
        becomeFollower(a.term());                                        // a current leader exists
        resetElectionTimer();
        // ... the consistency check and appending: next article
    }
```

This short version is a placeholder: [log replication](info:log-replication) gives the full method, which replaces it.

```warn header="Reset the timer only for a legitimate leader"
Reset the election timer when you grant a vote or accept `AppendEntries` from the current leader, never on any message. If stale messages from a deposed leader reset followers' timers, they never notice it's gone.
```

## Testing it

`ElectionTests` starts clusters with different seeds and measures. It needs the whole node, so run it with `java -cp out ElectionTests` once you've added the code from the next two articles:

```java
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

public class ElectionTests {
    public static void main(String[] args) {
        firstLeader();
        killTheLeader();
        restartOldLeader();
        timeoutSpread();
        termInflation();
    }

    static void firstLeader() {
        List<Long> times = new ArrayList<>();
        for (long seed = 1; seed <= 20; seed++) {
            Cluster c = new Cluster(5, seed);
            c.waitForLeader(3000);
            times.add(c.sim.now());
        }
        Collections.sort(times);
        System.out.println("first leader, 20 seeds: min " + times.get(0) + " ms, median " + times.get(10)
                + " ms, max " + times.get(19) + " ms");
    }

    static void killTheLeader() {
        Cluster c = new Cluster(5, 7);
        c.waitForLeader(3000);
        Node old = c.leader();
        System.out.println("leader: node " + old.id + " in term " + old.currentTerm + " at " + c.sim.now() + " ms");
        long crashedAt = c.sim.now();
        old.crash();
        c.waitForLeader(3000);
        Node next = c.leader();
        System.out.println("after crash: node " + next.id + " in term " + next.currentTerm
                + ", " + (c.sim.now() - crashedAt) + " ms later");
    }

    static void restartOldLeader() {
        Cluster c = new Cluster(5, 7);
        c.waitForLeader(3000);
        Node old = c.leader();
        old.crash();
        c.waitForLeader(3000);
        old.restart();
        c.sim.runFor(1000);
        System.out.println("old leader after restart: " + old.role + " in term " + old.currentTerm
                + "; leader is node " + c.leader().id + "; violations: " + c.observer.violations.size());
    }

    static void timeoutSpread() {
        int[][] ranges = {{150, 300}, {150, 170}, {150, 150}};
        for (int[] r : ranges) {
            List<Long> times = new ArrayList<>();
            int failures = 0;
            for (long seed = 1; seed <= 20; seed++) {
                Cluster c = new Cluster(5, seed);
                for (Node node : c.nodes) {
                    node.electionMin = r[0];
                    node.electionMax = r[1];
                    node.resetElectionTimer();
                }
                if (c.waitForLeader(3000)) times.add(c.sim.now());
                else failures++;
            }
            Collections.sort(times);
            String stats = times.isEmpty() ? "" : ", median " + times.get(times.size() / 2)
                    + " ms, worst " + times.getLast() + " ms";
            System.out.printf("timeout %d-%d ms: %d of 20 without a leader after 3 s%s%n", r[0], r[1], failures, stats);
        }
    }

    static void termInflation() {
        Cluster c = new Cluster(5, 3);
        c.waitForLeader(3000);
        Node leader = c.leader();
        int lonely = (leader.id + 1) % 5;
        int[] others = new int[4];
        for (int i = 0, k = 0; i < 5; i++) if (i != lonely) others[k++] = i;
        c.net.partition(new int[]{lonely}, others);
        c.sim.runFor(4000);
        System.out.println("isolated node " + lonely + " reached term " + c.nodes[lonely].currentTerm
                + "; cluster leader node " + leader.id + " still in term " + leader.currentTerm);
        int oldTerm = leader.currentTerm;
        c.net.heal();
        long healed = c.sim.now();
        c.sim.runUntil(() -> c.leader() != null && c.leader().currentTerm > oldTerm, 3000);
        System.out.println("after heal: leader node " + c.leader().id + " in term " + c.leader().currentTerm
                + ", " + (c.sim.now() - healed) + " ms later; violations: " + c.observer.violations.size());
    }
}
```

Every number below is **virtual time** in our simulated network (1 to 3 ms per message), so it's identical on any machine.

```
first leader, 20 seeds: min 155 ms, median 172 ms, max 184 ms
leader: node 4 in term 1 at 161 ms
after crash: node 1 in term 2, 222 ms later
old leader after restart: FOLLOWER in term 2; leader is node 1; violations: 0
timeout 150-300 ms: 0 of 20 without a leader after 3 s, median 178 ms, worst 223 ms
timeout 150-170 ms: 0 of 20 without a leader after 3 s, median 155 ms, worst 165 ms
timeout 150-150 ms: 20 of 20 without a leader after 3 s
isolated node 4 reached term 17; cluster leader node 3 still in term 1
after heal: leader node 1 in term 19, 227 ms later; violations: 0
```

Let's read it line by line.

**A leader in about one election timeout.** From a cold start, the first node to time out (somewhere after 150 ms) asks for votes and wins a few milliseconds later. After the leader crashes, the others notice after their own timeouts and elect a new leader in a **higher** term.

**The old leader comes back as a follower.** It restarts in term 1 with its old log, hears from the leader of term 2, and steps down. It doesn't win leadership back, and the observer saw no violation.

**Randomness is what makes elections finish.** With timeouts drawn from 150 to 300 ms, every cluster elects a leader quickly. A narrower range (150 to 170 ms) still works here, helped by the 1 to 3 ms network jitter. With every timeout **exactly** 150 ms, none of the 20 clusters elected a leader in 3 seconds: all five nodes become candidates at the same instant, each votes for itself, nobody gets a majority, and all their timers expire together again, forever.

That last result depends on the harness. A version of this code built with real threads elects leaders even with identical timeouts, only slowly, because thread scheduling adds accidental randomness. Real machines have jitter too. Never rely on it: keep the randomization.

**Term inflation.** We cut one follower off for 4 seconds. Unable to hear the leader, it timed out over and over, raising its term each time, up to term 17, while the healthy cluster stayed in term 1. When the network healed, its messages carried term 17, which made the healthy leader step down. A new election followed and the cluster ended in term 19. Nothing was lost, but a healthy cluster was disrupted by a node that had nothing useful to offer. That's why production implementations add **pre-vote**: a node first asks whether it *would* win before it raises its term.

## What goes wrong

- **Counting a vote from an earlier term** toward the current election: two leaders in one term.
- **Not clearing `votedFor` when the term increases**, so a node never votes again.
- **Resetting the timer on every message**, including stale ones.
- **Forgetting the vote on restart**: the node can vote twice in a term (see [persistence and snapshots](info:persistence-snapshots)).
- **Identical or badly randomized timeouts**, or all nodes seeding their random generators the same way.

## Summary

- A follower that hears nothing for a random timeout increments its term, votes for itself, and asks for votes; a majority makes it leader.
- A vote is granted once per term, only to candidates whose log is at least as up to date.
- Replies from an older election must be ignored; counting voters in a set makes duplicates harmless.
- Any higher term demotes the receiver: that's Raft's fencing.
- In our simulation a leader appears in about one timeout; with identical timeouts, no leader ever appears.
- An isolated node inflates its term and disrupts the cluster when it returns; pre-vote prevents that.
