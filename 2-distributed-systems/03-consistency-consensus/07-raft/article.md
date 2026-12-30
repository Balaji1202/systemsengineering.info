# Raft

Every Kubernetes cluster stores its state in etcd, and a production etcd usually runs on three or five machines, each with a full copy. With five, you can kill any two and the cluster keeps working: the other three still agree on every change, in the same order. The algorithm that makes that possible is **Raft**: one node is elected leader, the leader puts every command into a log, and a command counts only once a **majority** of nodes has stored it. That's how a group of machines keeps one replicated log identical and acts as one reliable state machine ([consensus](info:consensus)).

Diego Ongaro and John Ousterhout published Raft in 2014 as "In Search of an Understandable Consensus Algorithm", with the explicit goal of being easier to understand than Paxos. Besides etcd, it runs inside Consul, CockroachDB, TiKV and many other systems.

This article explains the whole algorithm at the level of ideas: what each node stores, the two messages they exchange, how a leader is elected, how the log is replicated and committed, and which rules keep it safe. The deep dives that follow build it in Java and break it on purpose; you don't need them to understand Raft.

```smart header="Read the paper"
The Raft paper is unusually readable. Sections 1 to 5, with **Figure 2** (the whole algorithm on one page) beside you, are the best companion to this article. The interactive visualization at raft.github.io lets you crash nodes and watch elections happen.
```

## Three sub-problems

Raft splits consensus into three parts:

1. **Leader election:** choose one node to be the leader, and choose another when it fails.
2. **Log replication:** the leader accepts commands, appends them to its log, and copies them to the others, repairing any inconsistencies.
3. **Safety:** if any node has applied a log entry at some index, no node will ever apply a different entry at that index.

## Roles and terms

Each node is in one of three roles:

- **Follower:** passive. It answers the leader and candidates, and does nothing on its own.
- **Candidate:** a node trying to become leader.
- **Leader:** handles all client requests, and sends **heartbeats** so followers know it's alive.

![Raft roles: followers become candidates on timeout, candidates become leaders with a majority, and anyone steps down on seeing a higher term](raft-roles.svg)

Time is divided into **terms**, numbered 1, 2, 3 and so on. Each term starts with an election. If the election succeeds, one leader serves for the rest of the term; if the vote splits, the term ends with no leader and a new term (and election) starts.

![Terms on a timeline: each begins with an election; term 3 has a split vote and no leader](raft-terms.svg)

A term has **at most one leader**. Terms are Raft's logical clock ([clocks](info:clocks)): every message carries the sender's term, and

- a node that sees a **higher** term than its own adopts it and becomes a follower;
- a node rejects any message carrying a **lower** term.

That second rule is also Raft's **fencing** ([process pauses and fencing](info:process-pauses-fencing)): a deposed leader, however long it was paused, can't get anyone to accept its messages.

## What each node stores

Every node keeps three things on **durable storage**, written to disk before it answers any message:

- `currentTerm`: the latest term it has seen.
- `votedFor`: the candidate it voted for in the current term, if any.
- `log[]`: the entries. Each has an **index** (its position), the **term** in which a leader created it, and a **command**.

In memory, it keeps `commitIndex` (the highest entry known to be committed) and `lastApplied` (the highest entry applied to its state machine). A leader also tracks, per follower, `nextIndex` (the next entry to send it) and `matchIndex` (the highest entry known to be on it).

## Two messages

The whole protocol uses two RPCs.

**`RequestVote(term, candidateId, lastLogIndex, lastLogTerm)`** is sent by candidates. The receiver grants its vote only if all of these hold:

1. the candidate's term isn't older than the receiver's;
2. the receiver hasn't already voted for someone else in this term;
3. the candidate's log is **at least as up to date** as the receiver's: its last entry has a higher term, or the same last term and an index at least as large. This is the **election restriction**.

**`AppendEntries(term, leaderId, prevLogIndex, prevLogTerm, entries[], leaderCommit)`** is sent by the leader, both to replicate entries and, with an empty list, as a heartbeat. The receiver:

1. rejects it if the term is older than its own;
2. rejects it if its log has no entry at `prevLogIndex` with term `prevLogTerm` (the **consistency check**);
3. otherwise deletes any of its entries that **conflict** with the new ones (same index, different term) along with everything after them, appends the new entries it doesn't already have, and sets its `commitIndex` to `min(leaderCommit, index of the last new entry)`.

Everything else in Raft is about when to send these two messages, and what to do with the replies.

## Leader election

Followers expect a heartbeat regularly. A follower that hears nothing for its **election timeout** (typically chosen at random between 150 and 300 ms) becomes a candidate:

1. it increments its term;
2. votes for itself;
3. sends `RequestVote` to everyone else.

If it collects votes from a **majority** (counting its own), it becomes leader and immediately sends heartbeats. If a message from a legitimate leader (same or higher term) arrives first, it goes back to being a follower. If nobody wins, because several candidates **split the vote**, their timers expire again and a new term begins.

Since each node votes at most once per term and a winner needs a majority, two candidates can't both win the same term: any two majorities overlap in a node, and that node voted only once.

### Why the timeouts are random

If every follower used the same timeout, they would all become candidates at the same moment, each vote for itself, and split the vote again and again. Randomizing the timeout makes it very likely that one node times out first, asks for votes, and wins before anyone else wakes up.

In the simulation from the optional [leader election](info:leader-election) deep dive, five nodes with timeouts drawn from 150 to 300 ms elected a leader in a median of 178 ms over 20 runs, while with every timeout fixed at exactly 150 ms, none of the 20 clusters had a leader after 3 seconds. **Randomness is what makes elections terminate**: it's how Raft lives with the FLP result.

## Log replication

A client sends a command to the leader. The leader:

1. appends it to its own log, tagged with the current term;
2. sends it to every follower in `AppendEntries`;
3. once a **majority** (itself included) has stored the entry, marks it **committed**, applies it to its state machine, and replies to the client.

Followers learn the new commit index from the leader's next `AppendEntries` (a heartbeat or the next batch), and apply the entry then.

![A leader's log and its followers' logs, with each entry's term, and the commit index](raft-log.svg)

The **consistency check** keeps logs from drifting apart. Each `AppendEntries` names the entry just before the new ones (`prevLogIndex`, `prevLogTerm`). A follower whose log doesn't have that exact entry refuses, and the leader backs up and tries again from an earlier point, until it finds where the two logs agree. From there, the follower deletes anything that conflicts and takes the leader's entries. Like Git refusing a push that doesn't fast-forward, except that the leader always wins.

By induction this gives the **log matching property**: if two logs have an entry with the same index and term, the logs are identical up to that entry.

## The commit rule

A leader decides an entry is committed when a majority has stored it, with one subtle restriction: **a leader only commits entries from its own term by counting replicas.** Entries from earlier terms become committed indirectly, when an entry from the current term after them is committed.

Without this restriction, an entry from an older term can sit on a majority, then be overwritten by a later leader, after a client was told it was committed. The paper's Figure 8 shows the exact sequence, and the optional [Raft safety](info:raft-safety) deep dive reproduces it. To get old entries committed promptly, a new leader immediately appends an empty **no-op** entry in its own term.

## Why it's safe

Raft guarantees five properties (Figure 3 in the paper):

1. **Election safety:** at most one leader per term.
2. **Leader append-only:** a leader never overwrites or deletes entries in its own log.
3. **Log matching:** same index and term means identical history up to there.
4. **Leader completeness:** a committed entry is in the log of every later leader.
5. **State machine safety:** no two nodes apply different commands at the same index.

The key argument is for leader completeness. A committed entry is stored on a majority. A new leader needs votes from a majority. The two majorities share a node, and that node refuses to vote for a candidate whose log is less up to date than its own (the election restriction). So whoever wins already has every committed entry.

## What has to survive a crash

`currentTerm`, `votedFor` and the log must be on disk, flushed with `fsync`, **before** a node replies. Two examples of what goes wrong otherwise:

- A node votes for B, crashes before saving the vote, restarts, and votes for C in the same term. B and C can both reach a majority that includes this node: two leaders in one term.
- A follower acknowledges an entry it hasn't flushed, the leader counts it toward the majority and tells the client "committed", and the follower loses the entry in a power cut. The entry may now be on fewer nodes than a majority.

Everything else (`commitIndex`, the state machine) can be rebuilt: the commit index is relearned from the leader, and the state machine is rebuilt by replaying the log. That's why the flush is on the critical path of every write: each one costs a network round trip **and** a disk flush on a majority.

## Beyond the core

Real implementations add a few things on top of the core algorithm:

- **Snapshots.** The log can't grow forever. Each node periodically saves its state machine's state with the index and term of the last entry it includes, and discards the log up to there. A follower that's too far behind gets the snapshot instead of the entries.
- **Membership changes.** Switching from three nodes to five at once is dangerous: for a moment, the old three and the new five could form two separate majorities and elect two leaders. Raft changes membership **one server at a time** (or through a joint configuration in which decisions need majorities of both old and new), so old and new majorities always overlap. New nodes first join as non-voting **learners** until they've caught up.
- **Pre-vote.** A node that was cut off keeps timing out and raising its term; when it reconnects, its high term forces a healthy leader to step down. With pre-vote, a node first asks whether it *would* win before raising its term.
- **Linearizable reads.** As [consistency models](info:consistency-models) explained, reading from a follower, or even from a leader that may have been deposed, can be stale. Reads go through the log, or use ReadIndex or leases.
- **Client deduplication.** A client whose request timed out may retry a command that did commit. The state machine remembers each client's last request number and ignores repeats, so retries are applied once.

Section 8 of the paper covers client interaction. Single-server membership changes, pre-vote and the ReadIndex technique are described in Ongaro's 2014 PhD thesis, "Consensus: Bridging Theory and Practice", which extends the paper.

## What testing can and can't tell you

Raft's core fits in a few hundred lines of code, and is still hard to get right. The bugs live in rare interleavings: a leader crashing at one exact moment, a node restarting in the middle of one particular election. Random failure testing finds the blatant mistakes in seconds and can run for a very long time without hitting the subtle ones. The optional deep dives show both happening. Serious implementations therefore combine targeted tests for known dangerous scenarios, long randomized runs, model checking (Raft has a TLA+ specification), and independent testing in the style of Jepsen.

```warn header="Implement from Figure 2"
Most broken Raft implementations come from blog posts and memory. Figure 2 of the paper specifies every rule; each one that looks optional prevents a specific disaster. Reset the election timer only when you grant a vote or hear from the current leader, not on every message; ignore replies to requests from an older term; and persist before you reply.
```

## Summary

- Raft keeps one replicated log through a single **leader** per **term**. Terms are a logical clock and a fencing token.
- Two RPCs: `RequestVote` (elections) and `AppendEntries` (replication and heartbeats).
- Elections: a follower that hears nothing for a random timeout stands as a candidate and needs a majority; randomization prevents endless split votes.
- Replication: an entry is committed once a majority stores it, counting only current-term entries directly. The consistency check keeps logs identical.
- Safety rests on majorities overlapping plus the election restriction: every new leader already has every committed entry.
- Term, vote and log must be flushed to disk before replying. Snapshots, one-at-a-time membership changes, pre-vote, linearizable reads and client deduplication complete a production system.
