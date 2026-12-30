# Consistent hashing and rebalancing

When you split data across machines yourself, the first function you write is `shardFor(key)`. It looks harmless. Then the team adds a machine, `shardFor` changes, and suddenly most of your data is on the "wrong" machine. This trap is common enough to have a named solution, **consistent hashing**, which you'll meet in caches, load balancers, CDNs, and distributed databases.

This article shows the problem with numbers, builds consistent hashing in Java, and then covers two questions every [partitioned](info:partitioning) system must answer: how to move data when nodes come and go, and how to look things up by something other than the partition key.

## The obvious way: hash mod N

Pick the node with `hash(key) % N`, where N is the number of nodes. Keys spread evenly. The flaw appears the moment N changes: the result depends on N, so almost every key's node changes with it.

## Consistent hashing

Picture the hash values arranged in a **ring**, from 0 up to the largest 64-bit value, wrapping around. Place each node at a point on the ring by hashing its name. To find a key's node, hash the key onto the ring and walk **clockwise** to the first node.

![A hash ring, before and after adding a node](consistent-hashing-ring.svg)

When you **add** a node, it takes over only the keys between itself and the previous node on the ring. Every other key stays where it was. When you **remove** a node, its keys move to the next node clockwise, and nothing else moves.

A `TreeMap` is a natural ring: `tailMap(hash)` finds the points at or after a key's position, and if there are none, the key wraps around to the first point.

```java
import java.nio.ByteBuffer;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.SortedMap;
import java.util.TreeMap;
import static java.nio.charset.StandardCharsets.UTF_8;

public class ConsistentHashing {

    /** A hash ring: each node sits at many points; a key belongs to the first point clockwise. */
    static final class Ring {
        private final TreeMap<Long, String> points = new TreeMap<>();
        private final int virtualNodes;

        Ring(List<String> nodes, int virtualNodes) {
            this.virtualNodes = virtualNodes;
            nodes.forEach(this::add);
        }

        void add(String node) {
            for (int v = 0; v < virtualNodes; v++) points.put(hash(node + "#" + v), node);
        }

        void remove(String node) {
            for (int v = 0; v < virtualNodes; v++) points.remove(hash(node + "#" + v));
        }

        String nodeFor(String key) {
            SortedMap<Long, String> tail = points.tailMap(hash(key));
            return tail.isEmpty() ? points.firstEntry().getValue()     // wrap around the ring
                                  : tail.get(tail.firstKey());
        }
    }

    static long hash(String s) {
        try {
            byte[] d = MessageDigest.getInstance("MD5").digest(s.getBytes(UTF_8));
            return ByteBuffer.wrap(d).getLong();
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    static List<String> nodes(int n) {
        List<String> list = new ArrayList<>();
        for (int i = 0; i < n; i++) list.add("cache-" + i);
        return list;
    }

    public static void main(String[] args) {
        List<String> keys = new ArrayList<>();
        for (int i = 0; i < 100_000; i++) keys.add("user:" + i);

        // 1. hash(key) mod N, going from 4 to 5 nodes
        int moved = 0;
        for (String k : keys) {
            if (Math.floorMod(hash(k), 4) != Math.floorMod(hash(k), 5)) moved++;
        }
        System.out.printf("mod N, 4 -> 5 nodes:              %4.1f%% of keys move%n", 100.0 * moved / keys.size());

        // 2. consistent hashing, going from 4 to 5 nodes
        Ring ring = new Ring(nodes(4), 200);
        Map<String, String> before = new HashMap<>();
        for (String k : keys) before.put(k, ring.nodeFor(k));
        ring.add("cache-4");
        moved = 0;
        for (String k : keys) if (!ring.nodeFor(k).equals(before.get(k))) moved++;
        System.out.printf("consistent hashing, 4 -> 5 nodes: %4.1f%% of keys move%n", 100.0 * moved / keys.size());

        // 3. how even is the load with 1, 10 and 200 points per node?
        for (int vn : new int[]{1, 10, 200}) {
            Ring r = new Ring(nodes(5), vn);
            Map<String, Integer> count = new HashMap<>();
            for (String k : keys) count.merge(r.nodeFor(k), 1, Integer::sum);
            int max = count.values().stream().max(Integer::compare).orElse(0);
            int min = count.values().stream().min(Integer::compare).orElse(0);
            System.out.printf("%3d virtual nodes per server: busiest %4.1f%%, lightest %4.1f%% (even = 20%%)%n",
                    vn, 100.0 * max / keys.size(), 100.0 * min / keys.size());
        }
    }
}
```

```bash
java ConsistentHashing.java
```

```
mod N, 4 -> 5 nodes:              80.1% of keys move
consistent hashing, 4 -> 5 nodes: 22.2% of keys move
  1 virtual nodes per server: busiest 38.9%, lightest  9.6% (even = 20%)
 10 virtual nodes per server: busiest 29.2%, lightest 11.0% (even = 20%)
200 virtual nodes per server: busiest 22.2%, lightest 19.0% (even = 20%)
```

With `hash % N`, adding **one** node to four moved **four fifths** of all keys. In a cache, that means roughly 80% of lookups suddenly miss and fall through to the database, all at once, right when you were adding capacity because load was high ([caching patterns](info:caching-patterns) calls this a stampede). In a database, it means copying most of the data across the network.

With consistent hashing, 22% of keys moved: exactly the share the new node now owns (with five nodes, about a fifth each). That's the minimum possible: the new node has to get its keys from somewhere, and nothing else moved.

## Virtual nodes

The last three lines show the second idea. With **one** point per server, the arcs between points have random lengths, so one server owned 39% of the keys and another under 10%: a four-to-one imbalance.

The fix is **virtual nodes**: put each physical server at many points on the ring (here `cache-0#0`, `cache-0#1`, …). With 200 points per server, the busiest held 22% and the lightest 19%. Virtual nodes have two more benefits:

- **Weighting:** give a bigger machine more points, and it gets a proportionally bigger share.
- **Graceful failure:** when a server is removed, its many small arcs are spread around the ring, so its keys are shared out among *all* the remaining servers rather than dumped on one neighbor (the first task measures this).

## Other ways to rebalance

Consistent hashing isn't the only answer. Most databases use one of these:

- **A fixed number of partitions, many more than nodes.** Create, say, 1,024 partitions up front (by hash), and assign whole partitions to nodes. A new node takes a few partitions from each existing one; keys never change partition, only partitions change node. Kafka topics, Elasticsearch indexes, and Couchbase work this way. The partition count must be chosen well at the start, because changing it later is expensive.
- **Hash slots:** Redis Cluster uses 16,384 slots (`CRC16(key) mod 16384`) mapped to nodes; moving a slot moves its keys. It's the fixed-partition idea with a specific number.
- **Dynamic splitting:** partitions split when they grow too large and merge when they shrink (HBase, MongoDB, CockroachDB). The number of partitions follows the data volume.

Whatever the scheme, rebalancing moves a lot of data while the system serves traffic. It should be **throttled**, restartable, and visible, and in many systems a person approves it.

```warn header="Automatic rebalancing can make things worse"
If a node is merely slow (a long GC pause, a noisy neighbor), an automatic system may declare it dead and start moving its data to the others. The move adds load to every node, more of them become slow, and the cluster spirals down. Throttle rebalancing, and be wary of triggering it from short-lived symptoms.
```

## Secondary indexes in a partitioned system

You'll always have queries on fields that aren't the partition key: find a user by email when users are partitioned by id, find orders by status. Two designs:

**Local indexes** (also called document-partitioned). Each partition indexes only its own data. A write touches one partition, which is cheap. But a query by the indexed value must go to **every** partition and merge the results: scatter-gather, as slow as the slowest partition. This is the common default (Postgres's partitioned tables, MongoDB, Elasticsearch, Cassandra's secondary indexes).

**Global indexes** (term-partitioned). One index covers all data, and the index itself is partitioned by the indexed value: emails starting with a–f on one node, and so on. A lookup goes to the one index partition that holds the value. But a write to one record may need to update index entries on other partitions, so global indexes are usually updated **asynchronously**, and can briefly miss recent writes (DynamoDB's global secondary indexes behave this way).

The practical rules: know which kind your database has, and design hot queries around the partition key. For a lookup like "user by email", a common answer is a small separate table keyed by email that maps to the user id, maintained alongside the users table.

## Routing: which node has my key?

A request has to reach the node that owns its key. Three ways:

- **Any node forwards:** the client talks to any node, which forwards the request (Cassandra's coordinator does this).
- **A routing tier:** a proxy that knows the mapping (Vitess, MongoDB's `mongos`, many cache proxies).
- **A smart client:** the client library knows the mapping and connects directly (Redis Cluster clients, Kafka clients).

The mapping itself is data that every router must agree on, usually kept in a coordination service built on [consensus](info:consensus). During a rebalance, some routers have the old mapping for a while; requests that land on the wrong node must be redirected (Redis Cluster's `MOVED` reply) rather than answered with "not found".

## What goes wrong in real systems

- **`hash(key) % N` for sharding a cache,** discovered during the first scale-up as a stampede.
- **Too few virtual nodes,** so one machine carries several times its share.
- **Automatic rebalancing triggered by a slow node,** spreading the problem.
- **Scatter-gather queries on a hot path,** with p99 set by the slowest partition.
- **A global index that lags,** so a just-registered user "doesn't exist" when looked up by email.

## Summary

- `hash(key) % N` moves about 80% of keys when going from 4 to 5 nodes; consistent hashing moved 22%, the new node's fair share.
- On a hash ring, a key belongs to the next node clockwise; adding or removing a node only affects its neighbors' keys.
- Virtual nodes even out the load (39% versus 10% with one point per server, 22% versus 19% with 200) and spread a failed node's keys over all the others.
- Databases also rebalance with fixed partition counts, hash slots, or dynamic splitting. Throttle rebalancing and watch for slow-node cascades.
- Local secondary indexes make writes cheap and lookups scatter; global ones make lookups direct and updates asynchronous.
