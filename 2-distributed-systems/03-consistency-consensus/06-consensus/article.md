# Consensus

Think of a team deciding which branch to release. Someone proposes, people reply, and at the end the group needs **one** answer that everyone, including the person who was offline, will accept later. Replicated systems need the same thing thousands of times a second, with machines that crash and messages that vanish. That problem is called **consensus**, and it sits underneath leader election, distributed locks, configuration stores (etcd, ZooKeeper, Consul) and replicated databases.

## What consensus means

A group of nodes must agree on a value such that:

- **Agreement:** no two nodes decide different values.
- **Validity:** the decided value was proposed by some node; it isn't invented.
- **Integrity:** a node decides at most once.
- **Termination:** every node that doesn't crash eventually decides.

The first three are **safety** properties: nothing bad ever happens. The last is **liveness**: something good eventually happens.

In practice we need agreement on a **sequence** of values: an ordered log of commands that every replica applies in the same order. If all replicas start in the same state and apply the same commands in the same order, they end in the same state. This is the **replicated state machine** approach. Consensus decides *the log*; the log drives *the database*.

![Clients send commands to a consensus module; every replica applies the same log in the same order](consensus-replicated-state-machine.svg)

```smart header="A small state machine"
A bank account is a state machine: deposits and withdrawals in, balance out, and the same operations in the same order always give the same balance. A replicated state machine is that idea spread over several machines, with consensus deciding the order of the operations.
```

## Why it's hard: FLP

In 1985, Fischer, Lynch and Paterson proved what's now called the **FLP result**: in a fully **asynchronous** system, where messages can take arbitrarily long (so you can't tell a slow node from a dead one, as in [unreliable networks](info:unreliable-networks)), **no deterministic algorithm can guarantee that consensus terminates if even one node may crash.**

That sounds like the end of the field, and it isn't. Real systems escape it by relaxing an assumption:

- **Timeouts** (partial synchrony): assume that delays are *usually* bounded, and use timeouts to suspect failures.
- **Randomization:** Raft's randomized election timeouts, for example.

FLP tells you where to expect trouble: in **liveness**, not safety. A well-designed algorithm never decides two different values, even when the network misbehaves; it may just fail to make progress for a while (during an election, or when too many nodes are down).

## Quorums: why a majority

The central trick is to require agreement from a **majority** of nodes, a **quorum**, instead of all of them. For `n` nodes a majority is `n / 2 + 1` (integer division). Two facts make it work:

1. **Any two majorities share at least one node.** If a value was accepted by one majority, any later majority (say, the one that elects the next leader) includes at least one node that knows about it. Information can't fall between two decisions.
2. **A majority can make progress without the rest.** The system tolerates `n - majority` failed nodes.

Let's check both by brute force: for each cluster size, list every set of nodes that forms a majority and test every pair for overlap.

The program stores a set of nodes as the bits of an `int`: bit `i` is 1 when node `i` is in the set. With `n` nodes, the numbers from `0` to `2^n - 1` (written `1 << n` in Java) are every possible set, `Integer.bitCount(set)` is the set's size, and `q1 & q2` is the set of nodes two sets have in common.

```java
import java.util.ArrayList;
import java.util.List;

/** For n nodes: the majority size, the failures tolerated, and a check that every two majorities overlap. */
public class Majorities {
    public static void main(String[] args) {
        System.out.println("nodes  majority  failures tolerated  majorities  all pairs overlap");
        for (int n = 1; n <= 7; n++) {
            int majority = n / 2 + 1;
            List<Integer> quorums = new ArrayList<>();           // each subset as a bitmask
            for (int set = 0; set < 1 << n; set++) {
                if (Integer.bitCount(set) >= majority) quorums.add(set);
            }
            boolean overlap = true;
            for (int q1 : quorums) {
                for (int q2 : quorums) {
                    if ((q1 & q2) == 0) overlap = false;         // two majorities with no node in common?
                }
            }
            System.out.printf("%5d  %8d  %18d  %10d  %s%n", n, majority, n - majority, quorums.size(), overlap);
        }
    }
}
```

```
nodes  majority  failures tolerated  majorities  all pairs overlap
    1         1                   0           1  true
    2         2                   0           1  true
    3         2                   1           4  true
    4         3                   1           5  true
    5         3                   2          16  true
    6         4                   2          22  true
    7         4                   3          64  true
```

Look at 4 and 6. **An even-sized cluster tolerates no more failures than the odd size below it**, but costs another machine and needs one more acknowledgement per write. That's why consensus clusters are almost always **3 or 5 nodes**, occasionally 7. Five is the usual choice for something critical: it survives one node down for maintenance *and* one unexpected failure at the same time.

Here's the same rule seen from a running cluster: crash some followers, then try to commit ten writes.

```
cluster of 3:  0 down: 10/10  1 down: 10/10  2 down:  0/10
cluster of 5:  0 down: 10/10  1 down: 10/10  2 down: 10/10  3 down:  0/10
cluster of 7:  0 down: 10/10  1 down: 10/10  2 down: 10/10  3 down: 10/10  4 down:  0/10
```

Exactly the table: the moment fewer than a majority remain, **nothing commits**. The cluster chooses safety over availability, the CP choice from [CAP and PACELC](info:cap-pacelc). (The output is from the Raft simulation built in the optional deep dives that follow [the Raft overview](info:raft).)

## The algorithms

- **Paxos** (Leslie Lamport, written in 1989 and published in 1998): the original, famously hard to understand and harder to implement as a complete system.
- **Multi-Paxos**, **Viewstamped Replication**, **Zab** (ZooKeeper's protocol) and **Raft** (Diego Ongaro and John Ousterhout, 2014) are different designs of the same core idea: a leader orders the log, and a majority must store each entry.
- **Raft** was designed explicitly to be **understandable**, and it has become the default for new systems: etcd, Consul, CockroachDB, TiKV and Kafka's KRaft controller all use Raft or a close variant. That's why the [next article](info:raft) explains it.

All of them work through a **leader** in normal operation. One node accepts client commands, appends them to its log, replicates them, and declares an entry **committed** once a majority has stored it. If the leader fails, the others elect a new one. The hard part, and the heart of Raft, is making sure that **a new leader always has every committed entry**, and that **an old leader can't interfere**.

## What consensus gives you, and what it costs

It gives you:

- a single agreed order of operations;
- linearizable writes;
- automatic failover without losing *committed* data;
- protection against split brain.

It costs:

- **Latency:** every write waits for a majority to store it durably (a network round trip plus a disk flush, see [crash safety](info:crash-safety)).
- **Throughput limited by one leader:** all writes flow through it.
- **Availability:** a majority must be up and able to talk.
- **Complexity:** the bugs are subtle, and ordinary tests miss many of them.

So consensus is used for **small, critical data**: configuration, leader locks, cluster membership, the state of a Kubernetes cluster in etcd. Bulk data is usually [partitioned](info:partitioning), with a separate consensus group **per partition**, as CockroachDB, TiDB and Spanner do.

```warn header="Crash faults, not lies"
Paxos and Raft tolerate nodes that **crash** or are slow. They don't tolerate nodes that **lie**: a buggy or malicious node that sends wrong data can break them. Tolerating that (Byzantine faults) needs different, more expensive algorithms, usually with 3f + 1 nodes to survive f liars.
```

## Mistakes to avoid

- **Even-sized clusters**: paying for a machine that adds no fault tolerance.
- **Too few failure domains**: five nodes in one rack, or three in one availability zone, and one failure takes the majority.
- **Slow disks on a majority of nodes**: a write waits for the slowest member of the fastest majority.
- **Consensus for bulk data**: everything funnels through one leader.

## Summary

- Consensus: nodes agree on a value (in practice a log) that never changes once decided, even with crashes and lost messages.
- Replicated state machines apply the agreed log in order, so every replica reaches the same state.
- FLP: no deterministic algorithm guarantees termination in a fully asynchronous system with crashes. Real systems use timeouts and randomness, and keep safety always.
- Majority quorums work because any two majorities overlap. A cluster of `n` tolerates `n - (n/2 + 1)` failures; use 3 or 5 nodes, not even numbers.
- Consensus costs latency, leader throughput and availability without a majority, so it's used for small, critical data.
