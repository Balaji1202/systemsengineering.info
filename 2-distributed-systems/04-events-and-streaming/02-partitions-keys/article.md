# Partitions and keys

In a chat app you render messages in order *within a conversation*. You don't care about the order between two unrelated conversations. That's exactly Kafka's ordering guarantee: order within a **partition**, none between partitions. The skill is choosing the **key** so that records that must stay in order share a partition, while the load still spreads across all of them.

This article shows how a record picks its partition, measures what happens with good and bad keys, and explains why the partition count is hard to change later.

## How a record picks its partition

A producer sends a record with an optional **key**. If there's a key, the default partitioner hashes it with murmur2 and takes the result modulo the number of partitions. **The same key always goes to the same partition**, as long as the partition count doesn't change.

You can call the same function yourself:

```java
import org.apache.kafka.common.utils.Utils;
import java.nio.charset.StandardCharsets;

public class WhichPartition {
    static int partitionFor(String key, int partitions) {
        byte[] bytes = key.getBytes(StandardCharsets.UTF_8);
        return Utils.toPositive(Utils.murmur2(bytes)) % partitions;   // what the default partitioner does
    }

    public static void main(String[] args) {
        for (String key : new String[]{"user0", "user1", "user2", "user3"}) {
            System.out.println(key + " -> " + partitionFor(key, 6) + " of 6, " + partitionFor(key, 12) + " of 12");
        }
    }
}
```

```
user0 -> 3 of 6, 9 of 12
user1 -> 0 of 6, 6 of 12
user2 -> 5 of 6, 5 of 12
user3 -> 5 of 6, 11 of 12
```

Keep the right-hand column in mind; we'll need it at the end.

If there's **no key**, the producer spreads records across partitions itself. It doesn't alternate record by record: it fills a batch for one partition, then moves on to another (the "sticky" partitioner), because full batches are cheaper to send. That's why all 1,000 keyless records in [The log abstraction](info:log-abstraction) landed in a single partition: a small burst fits in a few batches for one partition.

![Keys hashed to partitions](partitions-keys-hashing.svg)

## Order per key, measured

Let's check the guarantee. Create a topic with 6 partitions, send 3,000 events for 10 users, each event carrying a per-user sequence number, then read everything back and look for disorder:

```java
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import java.time.Duration;
import java.util.*;

public class KeyOrder {
    static final String BOOTSTRAP = System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092");

    public static void main(String[] args) throws Exception {
        String topic = "user-events-" + System.currentTimeMillis();
        try (var admin = Admin.create(Map.of("bootstrap.servers", BOOTSTRAP))) {
            admin.createTopics(List.of(new NewTopic(topic, 6, (short) 1))).all().get();
        }

        // 3,000 events for 10 users, each carrying a per-user sequence number
        try (var producer = new KafkaProducer<String, String>(Map.of(
                "bootstrap.servers", BOOTSTRAP,
                "key.serializer", StringSerializer.class,
                "value.serializer", StringSerializer.class))) {
            int[] seq = new int[10];
            for (int i = 0; i < 3000; i++) {
                int user = i % 10;
                producer.send(new ProducerRecord<>(topic, "user" + user, String.valueOf(seq[user]++)));
            }
        }

        Map<String, Set<Integer>> partitionsPerKey = new TreeMap<>();
        Map<String, Integer> lastSeq = new HashMap<>();
        int[] perPartition = new int[6];
        int outOfOrder = 0, read = 0;

        try (var consumer = new KafkaConsumer<String, String>(Map.of(
                "bootstrap.servers", BOOTSTRAP,
                "group.id", "key-order-check",
                "auto.offset.reset", "earliest",
                "key.deserializer", StringDeserializer.class,
                "value.deserializer", StringDeserializer.class))) {
            consumer.subscribe(List.of(topic));
            while (read < 3000) {
                for (var r : consumer.poll(Duration.ofSeconds(1))) {
                    read++;
                    perPartition[r.partition()]++;
                    partitionsPerKey.computeIfAbsent(r.key(), k -> new TreeSet<>()).add(r.partition());
                    int s = Integer.parseInt(r.value());
                    if (s != lastSeq.getOrDefault(r.key(), -1) + 1) outOfOrder++;
                    lastSeq.put(r.key(), s);
                }
            }
        }
        System.out.println("partitions per key: " + partitionsPerKey);
        System.out.println("out-of-order events: " + outOfOrder);
        System.out.println("events per partition: " + Arrays.toString(perPartition));
    }
}
```

`Admin` is the client for managing topics; `auto.offset.reset=earliest` makes a brand-new consumer group start from the beginning of the topic instead of the end. ([Consumer groups](info:consumer-groups) covers groups properly.)

```
partitions per key: {user0=[3], user1=[0], user2=[5], user3=[5], user4=[1], user5=[4], user6=[0], user7=[1], user8=[4], user9=[3]}
out-of-order events: 0
events per partition: [600, 600, 0, 600, 600, 600]
```

Two facts to notice.

**Order per key held.** Every user's events landed in exactly one partition, and a consumer reading that partition saw them in the order they were sent: zero out-of-order events. The partitions match what `WhichPartition` predicted.

**Ten keys on six partitions did not spread evenly.** Five partitions got two users each, and partition 2 got nothing. With few distinct keys, hashing doesn't balance. You want many more distinct keys than partitions: with thousands of users, each partition gets close to a sixth of the traffic.

## Skew: the hot partition

Real keys are not uniform. One celebrity account, one huge tenant or one viral product can carry a large share of all events. Send 6,000 events where 80 percent belong to one key and the rest to 500 ordinary users, then read each partition's end offset (which, in a fresh topic, is its record count):

```java
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.admin.OffsetSpec;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.StringSerializer;
import java.util.*;
import java.util.concurrent.ThreadLocalRandom;

public class Skew {
    public static void main(String[] args) throws Exception {
        String topic = "feed-events-" + System.currentTimeMillis();
        var admin = Admin.create(Map.<String, Object>of("bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092")));
        admin.createTopics(List.of(new NewTopic(topic, 6, (short) 1))).all().get();

        try (var producer = new KafkaProducer<String, String>(Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "key.serializer", StringSerializer.class,
                "value.serializer", StringSerializer.class))) {
            var random = ThreadLocalRandom.current();
            for (int i = 0; i < 6000; i++) {
                String key = random.nextDouble() < 0.8
                        ? "celebrity"                                // 80% of traffic: one account
                        : "user" + random.nextInt(500);              // the rest: 500 ordinary users
                producer.send(new ProducerRecord<>(topic, key, "post"));
            }
        }

        Map<TopicPartition, OffsetSpec> request = new HashMap<>();
        for (int p = 0; p < 6; p++) request.put(new TopicPartition(topic, p), OffsetSpec.latest());
        var ends = admin.listOffsets(request).all().get();
        long[] perPartition = new long[6];
        ends.forEach((tp, info) -> perPartition[tp.partition()] = info.offset());   // end offset = record count here
        System.out.println("events per partition: " + Arrays.toString(perPartition));
        admin.close();
    }
}
```

A typical run:

```
events per partition: [199, 169, 4994, 205, 215, 218]
```

Partition 2 holds 83 percent of the traffic. Everything for one key must be read by one consumer, in order, so that one consumer does most of the work while the others idle. Adding consumers doesn't help: as the next article shows, a group's parallelism is capped by its partitions, and the hot key occupies only one.

Defenses, the same ideas as in [Partitioning](info:partitioning):

- **Choose a finer key** when order is only needed at a finer level: per conversation instead of per user, per order instead of per customer.
- **Salt the key** (`celebrity#0` to `celebrity#9`) when you can give up ordering across that key's events and combine results later. The first task measures what this buys.
- **Handle the hot key separately**, with its own topic or consumer.
- **Monitor per-partition throughput and lag**, not only the topic total.

## Choosing the key

Ask: *what must be processed in order?* The answer is your key.

| Events | Good key | Why |
|---|---|---|
| Order lifecycle (placed, paid, shipped) | order id | One order's steps stay in order |
| Account balance changes | account id | A balance depends on the order of changes |
| User profile updates | user id | The last update must win |
| Independent log lines | none | No ordering needed; best spread |

A key that's too coarse (a tenant, a country) creates skew. A key that's too fine loses ordering you needed. When downstream correctness depends on order, also put a **sequence number or version** in the event, so a consumer can detect gaps or reordering instead of trusting the pipeline blindly.

## The partition count is a one-way door

The key-to-partition mapping uses the partition count, so **adding partitions moves keys**. Look again at the output of `WhichPartition`: `user0` goes to partition 3 of 6, but to partition 9 of 12. After you increase the count, new events for `user0` go to partition 9 while its older events still sit in partition 3. A consumer of partition 9 may process the new events before another consumer has finished the old ones: per-key order is broken during the change. It's the same problem as `hash mod N` in [Consistent hashing](info:consistent-hashing).

You can add partitions (`kafka-topics.sh --alter --partitions 12`), and you can never remove them. Plan for a one-time break in per-key ordering, or create a new topic and migrate. So:

- Choose the count from **target throughput and the number of consumers you'll ever want**, with headroom. Partitions roughly equal to your peak consumer count, often somewhere from 6 to 50 for ordinary topics, is a common starting point.
- Don't create hundreds "just in case": each partition costs file handles, memory, replication traffic and longer recovery after a broker failure.

## Two producer settings worth knowing now

- `linger.ms` and `batch.size` control batching. The producer waits up to `linger.ms` (5 ms by default in Kafka 4) to fill a batch of up to `batch.size` bytes (16 KB). Higher values mean bigger batches, more throughput and a little more latency.
- `acks` says how many replicas must have a record before the broker confirms it. `acks=all`, the default, waits for all in-sync replicas; combined with `min.insync.replicas=2` on a replicated topic, a confirmed write survives the loss of the leader. `acks=1` confirms once the leader has it and can lose the latest records if the leader dies; `acks=0` doesn't wait at all. It's the same durability trade-off as in [Replication](info:replication).

```warn header="A single broker proves nothing about durability"
The container in this chapter has one broker and replication factor 1. `acks=all` works, but there's no follower to fail over to. Everything in this chapter about ordering and keys holds; claims about surviving broker failures need a multi-broker cluster to test.
```

## What goes wrong

- **A missing or random key** when order mattered, so events for one entity are processed out of order.
- **A low-cardinality key** (a country code, a tenant) causing a hot partition.
- **Adding partitions** and silently breaking per-key order.
- **Assuming order across a whole topic.**
- **No per-partition monitoring**, so one overloaded partition hides inside a healthy-looking average.

## Summary

- A keyed record goes to `murmur2(key) mod partitions`: the same key always lands in the same partition, so its records stay in order.
- Keyless records are spread in batches, not one by one.
- Few distinct keys spread unevenly; one hot key makes one partition, and one consumer, do most of the work.
- Choose the key by asking what must stay in order; add a sequence number when consumers depend on it.
- Adding partitions remaps keys and breaks per-key order during the change. Choose the count carefully up front.
- `acks=all` with `min.insync.replicas=2` is the durable setting on a replicated topic.
