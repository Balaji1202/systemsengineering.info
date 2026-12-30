# Consistency models

A client saves an item and loads it again right away: `save(item)`, then `load(item.id)`. It expects the load to show what it saved. With one database that's nearly always true. With replicas, caches and several servers it often isn't: in [read consistency](info:read-consistency) we saw reads from a replica return yesterday's data right after a successful write.

A **consistency model** is a precise statement of what a reader is allowed to see after a write. Choosing one is a design decision, and what users see depends on it.

## Linearizability

The strongest guarantee for a single object (one key, one row, one register) is **linearizability**. A system is linearizable if it behaves as though there were **one copy of the data**, and every operation took effect **at a single instant** somewhere between the moment it was sent and the moment its reply arrived.

Two consequences follow:

1. **Recency.** Once a write has completed (the client got its acknowledgement), every read that *starts* after that moment, from any client, sees that write or a newer one.
2. **One order.** All clients agree on a single order of operations. Nobody sees a value, then an older one.

Let's look at histories on a timeline. Each bar is one operation, from the moment it was sent to the moment its reply arrived.

![Two histories on one register: a read that overlaps a write may return either value; a read that starts after the write completed must see it](consistency-models-histories.svg)

In the top history, client 2's read **overlaps** client 1's write of 5. The write might have taken effect before or after the read, so returning 0 is allowed. Client 3's read starts after the write completed, so it must return 5, and does: linearizable.

In the bottom history, client 3's read starts after the write was acknowledged, yet returns 0. No single order of instants explains that: **not linearizable**. This is exactly what a read from a lagging replica produces.

Linearizability is what most people *assume* they have. It's what you need for:

- unique usernames (two sign-ups with the same name must not both succeed);
- leader election and locks;
- a balance that must not be spent twice;
- any "check, then act" that must be atomic across clients.

## Check, then act

Here's the username case in miniature. Two clients sign up as `maya` at the same moment. First on a store where each client talks to its own replica, then on a single copy with an atomic compare-and-set:

```java
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/** Two sign-ups for the same username at the same moment. */
public class CheckThenAct {
    public static void main(String[] args) {
        // Eventually consistent: each client talks to its own replica; replication runs later.
        Map<String, String> replica1 = new HashMap<>(), replica2 = new HashMap<>();
        boolean aFree = !replica1.containsKey("maya");           // client A checks replica 1
        boolean bFree = !replica2.containsKey("maya");           // client B checks replica 2
        if (aFree) replica1.put("maya", "user-17");
        if (bFree) replica2.put("maya", "user-42");
        System.out.println("replicas: both sign-ups succeeded = " + (aFree && bFree)
                + " (replica1 " + replica1 + ", replica2 " + replica2 + ")");

        // Linearizable compare-and-set: one copy, one atomic step.
        Map<String, String> users = new ConcurrentHashMap<>();
        boolean aWins = users.putIfAbsent("maya", "user-17") == null;
        boolean bWins = users.putIfAbsent("maya", "user-42") == null;
        System.out.println("compare-and-set: A succeeded " + aWins + ", B succeeded " + bWins + " " + users);
    }
}
```

```
replicas: both sign-ups succeeded = true (replica1 {maya=user-17}, replica2 {maya=user-42})
compare-and-set: A succeeded true, B succeeded false {maya=user-17}
```

The replicas eventually exchange their writes and discover two users called `maya`, after both were told "welcome". The compare-and-set version is what a unique constraint in a single PostgreSQL primary gives you. Across machines, getting the same behavior needs **consensus**, which is coming in [the consensus article](info:consensus).

## What it costs

Linearizability needs coordination on every operation, usually through a leader and a majority of replicas. That costs:

- **Latency:** at least one round trip to a majority before answering.
- **Availability:** a replica cut off from the majority can't answer, because it can't know whether it has the latest value. The [next article](info:cap-pacelc) is about this trade-off.

So many systems are weaker by default and offer linearizable operations as an option: a strongly consistent read in DynamoDB, a read on the PostgreSQL primary instead of a replica, a linearizable read in etcd.

## Why follower reads are stale

Consider a replicated system with a leader, like the [Raft](info:raft) clusters later in this chapter. Every write goes into the leader's **log**, an ordered list of operations that the leader copies to the followers. The leader acknowledges a write once a majority has stored it; at that point the write is **committed**, and the position of the last committed entry is the **commit index**. Each node then **applies** committed entries, in order, to its own copy of the data. The followers learn that the write is committed, and apply it, only from the leader's **next** message. So right after the client hears "ok", most followers haven't applied the write yet, and a local read on a follower returns the old value.

This isn't a rare edge case; it's the normal timing. In the optional [Raft key-value store](info:raft-kv-store) deep dive, every one of 800 follower reads made right after an acknowledged write was stale.

Even the **leader** can be stale. A leader that has been cut off from the others, and doesn't know yet that a new leader was elected, still answers reads from its own copy. Systems make reads linearizable in one of three ways:

- **Send the read through the log.** Treat it like a write: replicate it, and answer when it's applied. Always correct, and as slow as a write.
- **ReadIndex.** The leader notes its commit index, confirms with a round of heartbeats to a majority that it's still the leader, waits until it has applied up to that index, then answers from local state. One round trip, no log entry. etcd serves linearizable reads this way by default.
- **Leader lease.** The leader assumes nobody else can be elected for a while after a successful heartbeat round, and answers locally during that time. Fastest, but it relies on bounded clock drift, which [clocks](info:clocks) warned about.

## The weaker models

From strongest to weakest:

- **Causal consistency:** operations related by cause and effect are seen by everyone in that order; unrelated ones may be seen in different orders. A reply never appears before the comment it answers. It's the strongest of these models that can stay available during a network partition.
- **Consistent prefix:** you see writes in an order that respects their causality, but possibly behind.
- **Monotonic reads:** you never see data go backwards (no newer value followed by an older one).
- **Read your writes:** you always see your own writes; other people's may lag. (See [read consistency](info:read-consistency).)
- **Eventual consistency:** if writes stop, replicas eventually converge. It says nothing about what you see in the meantime.

These are often enough. Feeds, view counters, profile pages and search results tolerate a little staleness, and relaxing them buys speed and availability. The skill is knowing **which operations need which guarantee**.

```warn header="Same words, different guarantees"
"Strongly consistent" doesn't mean the same thing across vendors. Ask: which model exactly (linearizable? serializable?), for what scope (one key, a transaction, one region?), under which settings (the default, or a special read option?), and what happens during failover. Independent testing, like the Jepsen analyses in the optional [Jepsen](info:jepsen) deep dive, has repeatedly found guarantees that hold only in the good case.
```

## What this means for clients

Ask, for each read a client does: is it linearizable, read-your-writes, or merely eventually consistent? Then design for it:

- Render the result of a mutation from the **response** of that mutation, not from an immediate re-fetch that may hit a replica.
- Use optimistic updates (show the expected result right away) and reconcile with the server's answer when it arrives.
- Make "check availability, then book" a **single server-side operation** that's atomic, not two requests from the browser.

## Summary

- A consistency model says what a reader may see after a write.
- **Linearizable:** behaves like one copy, each operation takes effect at one instant during its call. Once a write is acknowledged, every later read sees it.
- Linearizability is needed for uniqueness, locks, leader election and balances; it costs a round trip to a majority and availability during partitions.
- Follower reads in a leader-based system are usually stale right after a write. Linearizable reads go through the log, use ReadIndex, or use a leader lease.
- Weaker models (causal, monotonic reads, read your writes, eventual) are cheaper and often enough. Choose per operation, and ask vendors exactly what they guarantee.
