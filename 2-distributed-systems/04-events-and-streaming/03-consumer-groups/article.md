# Consumer groups and lag

A worker pool pulls tasks from a shared queue so that no task is done twice and the pool can grow or shrink. A **consumer group** is that idea applied to a partitioned log: the members of a group divide the partitions between them, so each record is handled by one member of the group. **Different groups** each receive every record, independently. That's how one topic feeds invoicing, analytics and search at the same time.

This article runs a group, watches partitions move between members, and then measures the number that tells you whether a consumer is healthy: **lag**.

## The rules

- A partition is assigned to **at most one consumer in a group** at a time. That's how Kafka keeps per-partition order while working in parallel.
- A consumer can own **several** partitions.
- The number of consumers doing useful work is **at most the number of partitions**. Extra consumers sit idle, as warm standbys.
- When members join, leave or die, the group **rebalances**: partitions are reassigned.
- The group stores its progress as a **committed offset** per partition, in an internal topic called `__consumer_offsets`.

## Watch it happen

The program below creates a topic with 6 partitions and starts consumers in the same group, `invoicing`, one virtual thread each. Each consumer polls in a loop and publishes what it currently owns:

```java
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.StringDeserializer;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.ConcurrentSkipListMap;
import java.util.concurrent.atomic.AtomicBoolean;

public class GroupDemo {
    static final String TOPIC = "invoices-" + System.currentTimeMillis();
    static final Map<String, List<Integer>> assignments = new ConcurrentSkipListMap<>();
    static final Map<String, AtomicBoolean> running = new HashMap<>();

    static void startConsumer(String name) {
        var flag = new AtomicBoolean(true);
        running.put(name, flag);
        Thread.ofVirtual().start(() -> {
            try (var consumer = new KafkaConsumer<String, String>(Map.of(
                    "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                    "group.id", "invoicing",
                    "group.protocol", "consumer",
                    "key.deserializer", StringDeserializer.class,
                    "value.deserializer", StringDeserializer.class))) {
                consumer.subscribe(List.of(TOPIC));
                while (flag.get()) {
                    consumer.poll(Duration.ofMillis(100));     // a member must keep polling to stay in the group
                    assignments.put(name, consumer.assignment().stream()
                            .map(TopicPartition::partition).sorted().toList());
                }
            }
            assignments.remove(name);
        });
    }

    static void show(String label) throws InterruptedException {
        Thread.sleep(8000);                                    // let the group settle
        System.out.println(label + " " + assignments);
    }

    public static void main(String[] args) throws Exception {
        try (var admin = Admin.create(Map.<String, Object>of("bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092")))) {
            admin.createTopics(List.of(new NewTopic(TOPIC, 6, (short) 1))).all().get();
        }
        startConsumer("c0");
        show("1 consumer: ");
        startConsumer("c1"); startConsumer("c2");
        show("3 consumers:");
        for (int i = 3; i < 7; i++) startConsumer("c" + i);
        show("7 consumers:");
        running.get("c0").set(false);
        show("c0 leaves:  ");
        running.values().forEach(f -> f.set(false));
        Thread.sleep(2000);
    }
}
```

```
1 consumer:  {c0=[0, 1, 2, 3, 4, 5]}
3 consumers: {c0=[0, 1], c1=[3, 4], c2=[2, 5]}
7 consumers: {c0=[0], c1=[3], c2=[2], c3=[1], c4=[5], c5=[4], c6=[]}
c0 leaves:   {c1=[3], c2=[2], c3=[1], c4=[5], c5=[4], c6=[0]}
```

One consumer owns everything. Three split the six partitions two each. With seven, six own one partition each and `c6` owns **nothing**: capacity beyond the partition count is wasted. When `c0` leaves, its partition 0 moves to the idle `c6`, and nobody else's assignment changes.

![A consumer group sharing six partitions](consumer-groups-assignment.svg)

`group.protocol=consumer` selects the consumer group protocol that became generally available in Kafka 4.0: the broker computes assignments and moves only the partitions that need to move. The older `classic` protocol, still the client default, has the consumers negotiate assignments among themselves, and with its default assignor every member stops briefly during each rebalance. Both give the same guarantees about who owns what.

```smart header="Share groups"
Kafka 4 also has **share groups** (often called "queues for Kafka"), where several consumers read the same partition and acknowledge records one by one, like a classic queue. They trade per-partition ordering for more parallelism than the partition count allows. They arrived in early 4.x releases as early access and preview before becoming production-ready, so check your version's release notes before relying on them. This chapter uses ordinary consumer groups throughout, because ordering per key is what most event-driven designs depend on.
```

## Offsets: how a group remembers

A consumer has two positions per partition:

- Its **position**: the offset of the next record it will read, in memory.
- The group's **committed offset**: the last position saved to `__consumer_offsets`.

After a restart or a rebalance, the new owner of a partition starts from the **committed** offset. So *when* you commit decides what happens to the records around a crash, which is the subject of [Delivery semantics](info:delivery-semantics).

Kafka's CLI shows a group's offsets:

```bash
docker exec se-kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 \
  --describe --group click-counter
```

```
GROUP           TOPIC                PARTITION  CURRENT-OFFSET  LOG-END-OFFSET  LAG
click-counter   clicks-1798604053736 0          7382            7671            289
click-counter   clicks-1798604053736 1          7640            7919            279
click-counter   clicks-1798604053736 2          8391            9255            864
```

`CURRENT-OFFSET` is the committed offset, `LOG-END-OFFSET` is where the next record will be written, and their difference is the **lag**.

## Lag, measured

**Consumer lag** is how many records the group still has to process. It's the most important health signal for a stream consumer: flat and small means the consumer keeps up; steadily growing means it's slower than the producers and the backlog is building, exactly like the queues in [Message queues](info:message-queues).

Let's build a small pipeline and watch it. A producer sends 200 click events per second to a topic with 3 partitions. A consumer spends 10 ms on each event, so one consumer can handle at most 100 per second. Every 10 seconds, a monitor uses `Admin` to compare the group's committed offsets with the partitions' end offsets. After 40 seconds, we add two consumers.

```java
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.admin.OffsetSpec;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicBoolean;

public class LagLab {
    static final String TOPIC = "clicks-" + System.currentTimeMillis();
    static final String GROUP = "click-counter";
    static final AtomicBoolean running = new AtomicBoolean(true);
    // timestamp of the record each partition's consumer is working on
    static final Map<Integer, Long> inFlightTimestamp = new ConcurrentHashMap<>();

    static void producer() {
        try (var producer = new KafkaProducer<String, String>(Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "key.serializer", StringSerializer.class,
                "value.serializer", StringSerializer.class))) {
            long next = System.nanoTime();
            for (int i = 0; running.get(); i++) {
                producer.send(new ProducerRecord<>(TOPIC, "user" + (i % 1000), "click"));
                next += 5_000_000;                                   // 200 events per second
                long sleep = next - System.nanoTime();
                if (sleep > 0) Thread.sleep(Duration.ofNanos(sleep));
            }
        } catch (InterruptedException e) { /* stop */ }
    }

    static void consumer() {
        try (var consumer = new KafkaConsumer<String, String>(Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "group.id", GROUP,
                "group.protocol", "consumer",
                "auto.offset.reset", "earliest",
                "enable.auto.commit", false,
                "max.poll.records", 50,
                "key.deserializer", StringDeserializer.class,
                "value.deserializer", StringDeserializer.class))) {
            consumer.subscribe(List.of(TOPIC));
            while (running.get()) {
                for (var r : consumer.poll(Duration.ofMillis(100))) {
                    inFlightTimestamp.put(r.partition(), r.timestamp());
                    Thread.sleep(10);                                // 10 ms of "work": 100 events per second
                }
                consumer.commitSync();                               // commit after processing the batch
            }
        } catch (InterruptedException e) { /* stop */ }
    }

    static void report(Admin admin, int second) throws Exception {
        var committed = admin.listConsumerGroupOffsets(GROUP).partitionsToOffsetAndMetadata().get();
        Map<TopicPartition, OffsetSpec> request = new HashMap<>();
        for (int p = 0; p < 3; p++) request.put(new TopicPartition(TOPIC, p), OffsetSpec.latest());
        var ends = admin.listOffsets(request).all().get();

        long total = 0;
        var perPartition = new ArrayList<Long>();
        for (int p = 0; p < 3; p++) {
            var tp = new TopicPartition(TOPIC, p);
            long end = ends.get(tp).offset();
            long done = committed.containsKey(tp) ? committed.get(tp).offset() : 0;
            perPartition.add(end - done);
            total += end - done;
        }
        long now = System.currentTimeMillis();
        long timeLag = inFlightTimestamp.values().stream().mapToLong(ts -> now - ts).max().orElse(0);
        System.out.printf("t=%3ds  lag=%6d  per partition=%s  time lag=%5.1fs%n",
                second, total, perPartition, timeLag / 1000.0);
    }

    public static void main(String[] args) throws Exception {
        try (var admin = Admin.create(Map.<String, Object>of("bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092")))) {
            admin.createTopics(List.of(new NewTopic(TOPIC, 3, (short) 1))).all().get();
            Thread.ofVirtual().start(LagLab::producer);
            Thread.ofVirtual().start(LagLab::consumer);
            for (int s = 10; s <= 110; s += 10) {
                Thread.sleep(10_000);
                report(admin, s);
                if (s == 40) {                                       // scale out to 3 consumers
                    System.out.println("        -- adding two consumers");
                    Thread.ofVirtual().start(LagLab::consumer);
                    Thread.ofVirtual().start(LagLab::consumer);
                }
            }
            running.set(false);
            Thread.sleep(1000);
        }
    }
}
```

The consumer commits after processing each batch; the next article explains why that order matters. The "time lag" column is the age of the oldest record any consumer is working on right now, from the timestamp the producer put in each record. On a laptop, a typical run:

```
t= 10s  lag=  1088  per partition=[248, 387, 453]  time lag=  6.0s
t= 20s  lag=  2119  per partition=[506, 738, 875]  time lag= 11.6s
t= 30s  lag=  3170  per partition=[752, 797, 1621]  time lag= 21.5s
t= 40s  lag=  4227  per partition=[1118, 1426, 1683]  time lag= 22.4s
        -- adding two consumers
t= 50s  lag=  4481  per partition=[788, 1664, 2029]  time lag= 26.8s
t= 60s  lag=  3581  per partition=[403, 1352, 1826]  time lag= 23.9s
t= 70s  lag=  2626  per partition=[57, 995, 1574]  time lag= 20.9s
t= 80s  lag=  2063  per partition=[1, 692, 1370]  time lag= 18.0s
t= 90s  lag=  1589  per partition=[5, 399, 1185]  time lag= 15.6s
t=100s  lag=  1114  per partition=[3, 118, 993]  time lag= 13.1s
t=110s  lag=   849  per partition=[6, 6, 837]  time lag= 10.7s
```

Your numbers will differ, but the shape should be the same. When the program stops, all three consumers leave the group at once, and the client may print a `Reconciliation failed` error with a stack trace while closing. It's harmless here: the run is over.

Read it in three parts.

**One consumer falls behind at a steady rate.** Lag grows by about 105 records per second: 200 arrive, a little under 100 are processed. With one consumer, this backlog never drains. Time lag grows too: by t=40 the consumer is working on clicks that are over 20 seconds old.

**Scaling out drains it, partition by partition.** After the extra consumers join (and a short pause while the group rebalances), each consumer owns one partition. Each partition receives about 67 events per second and its consumer handles about 100, so each drains at roughly 33 per second. Partition 0 started with the smallest backlog and was empty by t=80; partition 2 started with the largest and was still behind at the end.

**The drain arithmetic.** If records arrive at rate `a` and the group processes `c`, with `c > a`, a backlog of `L` drains in `L / (c − a)` seconds. Apply it **per partition**, because that's how the work is divided: partition 2's 2,029 records at 33 per second take about a minute, which matches the output. If `c ≤ a`, the backlog never drains: you need faster processing, batching, or more consumers, up to the partition count. A fourth consumer on this 3-partition topic would sit idle.

## Lag in messages and lag in time

The same lag in records can mean two seconds or two hours, depending on traffic. **Time lag**, the age of the oldest unprocessed record, is what users and downstream systems feel: "your invoice will appear in 20 seconds". Measure both, and alert on time lag and on **growth**, not on a fixed record count that's normal at peak and alarming at night.

Alerts that work for most consumers:

| Alert | Condition (example) | Catches |
|---|---|---|
| Falling behind | time lag above 60 s for 5 minutes | Too little capacity, a slow dependency |
| Growing backlog | lag increasing for 10 minutes | Capacity below arrival rate |
| Stuck consumer | no records processed for 5 minutes while lag is above zero | A hung consumer, a poison message |
| Stuck partition | one partition's lag growing while others are flat | A poison message, a hot key |

Compute them **per partition**. An average across partitions hides the one that's stuck. [Observability](info:observability-red) shows how to expose numbers like these as metrics.

## Rebalances and why they hurt

During a rebalance, partitions move, and the consumers involved stop processing them for a moment. Rebalances happen when:

- a consumer joins or leaves, which includes every restart during a deploy;
- a consumer doesn't call `poll()` within `max.poll.interval.ms` (5 minutes by default), because processing a batch took too long; the group declares it dead;
- a consumer stops sending heartbeats for longer than the session timeout (45 seconds by default), because the process died or froze.

Two consequences: a pause in processing, and records **processed again** by the new owner if the old one hadn't committed them yet.

What reduces the pain:

- Keep the work per poll short, or lower `max.poll.records`, so you stay well under `max.poll.interval.ms`.
- With the classic protocol, use the cooperative assignor and **static membership** (`group.instance.id`), so a quick restart doesn't reshuffle the group. The newer protocol moves only the partitions that need moving.
- Roll deploys gradually.
- Make processing **idempotent**, because a rebalance can replay records. The next two articles are about exactly that.

## Designing groups

- **One group per independent application** (invoicing, analytics, search indexing). Each gets every record.
- **Scale a group** by adding consumers, up to the partition count.
- **Scale beyond that** by adding partitions (with the ordering caveat from [Partitions and keys](info:partitions-keys)), or by processing records in parallel inside a consumer, with a thread per key so per-key order holds.

```warn header="Never share a group id between different applications"
If the email service and the analytics service both use `group.id=orders`, Kafka treats them as one application and splits the partitions between them. Each sees only part of the stream, and nothing reports an error.
```

## Summary

- A consumer group divides a topic's partitions among its members; each partition has one owner at a time. Different groups each read everything.
- Useful parallelism is capped by the partition count; extra consumers are idle.
- The committed offset is where a new owner resumes after a restart or rebalance.
- Lag is end offset minus committed offset. Watch it per partition, as a count and as time, and alert on growth and on stuck partitions.
- A backlog `L` drains in `L / (c − a)`, computed per partition, and only if capacity exceeds arrivals.
- Rebalances pause processing and can replay records; keep polls short and make processing idempotent.
