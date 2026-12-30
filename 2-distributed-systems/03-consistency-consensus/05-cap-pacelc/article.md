# CAP and PACELC

Offline-first apps, like a notes app or a field-service tool, face a real choice every time the phone loses its connection: let the user keep editing and merge later, or lock the screen until the server is reachable. Neither is "right", and the choice shapes the product. That is the same decision at the heart of the **CAP theorem**, one of the most quoted and most misunderstood results in distributed systems.

## What CAP says

CAP talks about three properties:

- **Consistency**, meaning **linearizability** ([consistency models](info:consistency-models)): the system behaves like a single copy.
- **Availability:** every request to a node that hasn't failed gets a non-error response.
- **Partition tolerance:** the system keeps working even if the network loses messages between nodes.

The theorem, conjectured by Eric Brewer and proved by Seth Gilbert and Nancy Lynch in 2002: **while the network is partitioned, a system must give up either consistency or availability.**

Why? Picture two nodes that can't talk to each other. A client writes `x = 2` to the first one. Another client reads `x` from the second. The second node can either answer with what it has (available, but possibly stale: not linearizable) or refuse to answer until it can check with the other side (consistent, but not available). There's no third option.

### What it doesn't say

- It's **not** "pick any two of three". A partition isn't something you choose; networks partition whether you like it or not. The real question is only: **when a partition happens, do you refuse some requests (stay consistent), or answer them and risk inconsistency (stay available)?**
- Without a partition, you can have both.
- CAP's "available" is strict: *every* non-failed node must answer. Real systems are more nuanced, so a system that refuses requests in a minority is still "available" in everyday language for most users.

## Watching CAP happen

Here's a five-node cluster running Raft, the consensus algorithm this chapter builds up to. A write needs a **majority** (three of five) to commit. We cut the current leader and one follower off from the other three, send a write to the old leader, then heal the network:

![A five-node cluster split into a minority of two and a majority of three](cap-pacelc-partition.svg)

```
partition: old leader 0 + node 1 cut off from [2, 3, 4]
  write to the old leader: in its log true, committed after 1.2 s false
  majority elected node 3 (term 3), committed 20/20 writes
  healed: old leader is FOLLOWER in term 3; lost-write survived false; replicas identical true (40 commands)
```

(This output comes from the simulated cluster in the optional [log replication](info:log-replication) deep dive. You don't need the code to follow what it shows.)

- The **minority** couldn't commit anything. The old leader still thought it was the leader, accepted the write into its own log, and tried to replicate it, but two nodes aren't a majority. The write was never acknowledged. This side chose **consistency** over availability.
- The **majority** stopped hearing from the leader, elected a new one, and kept committing writes. It stayed **available**, because it still had a quorum.
- After the heal, the old leader saw the higher term, **stepped down**, and its unacknowledged entry was replaced by the new leader's log. Nobody ever observed an inconsistency, and no acknowledged write was lost.

A system like this is called **CP**: during a partition it keeps consistency and gives up availability on the minority side.

An **AP** system makes the opposite choice: both sides keep accepting writes, and conflicts are resolved after the partition heals. Dynamo-style databases and offline-first apps with merge logic work this way. Everyone keeps working, and you inherit the conflict problem: concurrent edits, version vectors and merge rules (see [clocks](info:clocks) and [failover and split brain](info:failover-split-brain)).

## PACELC: the rest of the time

CAP only describes what happens during a partition, and most of the time there isn't one. Daniel Abadi's **PACELC** fills the gap:

> if there is a **P**artition, choose between **A**vailability and **C**onsistency; **E**lse, choose between **L**atency and **C**onsistency.

Even on a perfect day, a strongly consistent write must reach a majority before it's acknowledged. If the replicas are in three regions, that's a cross-region round trip on every write, and every linearizable read. A weaker mode answers from the nearest replica in a millisecond.

That second half is the trade-off you feel every day. A database configured for linearizability is slower **all the time** than the same database configured for weaker reads, not only during failures.

## Using CAP and PACELC well

- **Don't label whole databases.** "Mongo is CP, Cassandra is AP" is too coarse: behavior depends on configuration (read and write concerns, quorum sizes, consistency levels) and on the operation.
- **Decide per operation.** A system can be consistent for payments and available for the activity feed.
- **Decide the partition behavior deliberately, and test it.** Cut the network in a test environment and watch what each side does.
- **Explain it in product terms.** "During a network failure between regions, customers in the smaller region can browse but can't place orders" is a product decision, and it belongs in the design document.

```warn header="There is no CA"
A system described as "CA" (consistent and available, not partition-tolerant) is either a single machine, or a distributed system that hasn't been tested under a partition yet. When the network splits, it will give up one of the two anyway, usually in a way nobody chose.
```

## Summary

- CAP: while the network is partitioned, a system can't be both linearizable and fully available.
- Partitions aren't optional, so the choice is only what to do during one: refuse some requests (CP) or accept them and reconcile later (AP).
- In a majority-quorum system, the majority side keeps working and the minority side can't commit; an isolated old leader steps down when it reconnects.
- PACELC adds the everyday trade-off: without a partition, consistency still costs latency.
- Decide per operation, test the partition behavior, and describe it in terms users would notice.
