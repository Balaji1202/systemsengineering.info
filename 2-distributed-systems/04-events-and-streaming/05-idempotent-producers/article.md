# Idempotent producers and transactions

A `fetch` that's retried after a network error can arrive twice at the server; that's why payment APIs accept an [idempotency key](info:reliability-patterns). A Kafka producer retries too, when a request times out or a broker fails over, and without protection a retry can write the same record twice. The previous article dealt with duplicates on the consumer side. This one looks at the producer: how Kafka deduplicates retries, and how **transactions** make a read-process-write loop exactly-once, as long as it stays inside Kafka.

## The idempotent producer

When a producer has idempotence enabled (`enable.idempotence=true`, the default since Kafka 3.0), the broker gives it a **producer id**, and the producer numbers every record it sends to each partition with a **sequence number**. The broker remembers the last sequence numbers it wrote for each producer and partition:

- A batch with sequence numbers it has **already written** is a retry: the broker acknowledges it and doesn't write it again.
- A batch that **skips** numbers means something was lost in between: the broker rejects it with an error instead of leaving a gap.

You saw these fields in the segment dump in [The log abstraction](info:log-abstraction):

```
baseOffset: 3 lastOffset: 719 count: 717 baseSequence: 3 lastSequence: 719 producerId: 0 producerEpoch: 0 ...
| offset: 3 ... sequence: 3 payload: OrderPlaced 3
| offset: 4 ... sequence: 4 payload: OrderPlaced 4
```

Producer 0, sequence 3 to 719 for offsets 3 to 719. If that batch's acknowledgement had been lost and the producer had sent it again, the broker would have recognized producer 0's sequence range and discarded the copy. The cost is a little bookkeeping; the result is that **retries can't duplicate or reorder records within a partition**.

The safe producer settings, most of which are the Kafka 4 defaults:

```properties
enable.idempotence=true
acks=all
retries=2147483647
delivery.timeout.ms=120000
max.in.flight.requests.per.connection=5
# and on a replicated topic: min.insync.replicas=2
```

With these, a successful send means the record is on the leader and every in-sync replica, and retries keep going for up to two minutes without creating duplicates. Idempotence keeps order even with up to five requests in flight.

```warn header="Idempotence ends when the producer does"
The broker deduplicates by producer id. If your application crashes and restarts, the new producer gets a **new** id, and if your code sends the same business event again ("I'm not sure the last one went out"), the broker can't know it's a repeat. Retries inside one producer's life are safe; re-sends by your application are your problem. That's what event ids and the [outbox](info:outbox) are for.
```

## Transactions

A **Kafka transaction** lets a producer write to several partitions and topics **atomically**, and, most usefully, include the **consumer's offsets** in the same transaction. Records written in a transaction stay invisible to `read_committed` consumers until the transaction commits; if it aborts, they never become visible.

Here's the smallest example: commit one transaction, abort another, and read the topic with both isolation levels:

```java
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

public class AbortDemo {
    static final String TOPIC = "shipments-" + System.currentTimeMillis();

    static List<String> readAll(String isolation) {
        var seen = new ArrayList<String>();
        try (var consumer = new KafkaConsumer<String, String>(Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "group.id", "reader-" + isolation + System.nanoTime(),
                "auto.offset.reset", "earliest",
                "isolation.level", isolation,
                "key.deserializer", StringDeserializer.class,
                "value.deserializer", StringDeserializer.class))) {
            consumer.subscribe(List.of(TOPIC));
            for (int i = 0; i < 5; i++) consumer.poll(Duration.ofSeconds(1)).forEach(r -> seen.add(r.value()));
        }
        return seen;
    }

    public static void main(String[] args) throws Exception {
        try (var admin = Admin.create(Map.<String, Object>of("bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092")))) {
            admin.createTopics(List.of(new NewTopic(TOPIC, 1, (short) 1))).all().get();
        }
        try (var producer = new KafkaProducer<String, String>(Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "transactional.id", "shipping-writer",
                "key.serializer", StringSerializer.class,
                "value.serializer", StringSerializer.class))) {
            producer.initTransactions();

            producer.beginTransaction();
            producer.send(new ProducerRecord<>(TOPIC, "ship 4821"));
            producer.send(new ProducerRecord<>(TOPIC, "ship 4822"));
            producer.commitTransaction();

            producer.beginTransaction();
            producer.send(new ProducerRecord<>(TOPIC, "ship 4823"));
            producer.send(new ProducerRecord<>(TOPIC, "ship 4824"));
            producer.flush();                 // the records are now in the log...
            producer.abortTransaction();      // ...but the transaction is aborted
        }
        System.out.println("read_uncommitted: " + readAll("read_uncommitted"));
        System.out.println("read_committed:   " + readAll("read_committed"));
        System.out.println("topic " + TOPIC);
    }
}
```

```
read_uncommitted: [ship 4821, ship 4822, ship 4823, ship 4824]
read_committed:   [ship 4821, ship 4822]
topic shipments-1798604262329
```

The aborted records **are in the log**: the default `read_uncommitted` consumer reads them. Dump the segment to see how a `read_committed` consumer knows to skip them (output trimmed):

```bash
docker exec se-kafka /opt/kafka/bin/kafka-dump-log.sh --print-data-log \
  --files /tmp/kafka-logs/shipments-1798604262329-0/00000000000000000000.log
```

```
baseOffset: 0 lastOffset: 1 count: 2 ... producerId: 10 ... isTransactional: true isControl: false
| offset: 0 ... payload: ship 4821
| offset: 1 ... payload: ship 4822
baseOffset: 2 lastOffset: 2 count: 1 ... producerId: 10 ... isTransactional: true isControl: true
| offset: 2 ... endTxnMarker: COMMIT coordinatorEpoch: 0
baseOffset: 3 lastOffset: 4 count: 2 ... producerId: 10 ... isTransactional: true isControl: false
| offset: 3 ... payload: ship 4823
| offset: 4 ... payload: ship 4824
baseOffset: 5 lastOffset: 5 count: 1 ... producerId: 10 ... isTransactional: true isControl: true
| offset: 5 ... endTxnMarker: ABORT coordinatorEpoch: 0
```

Each transaction ends with a **control record**, a `COMMIT` or `ABORT` marker, written by the broker. A `read_committed` consumer holds back transactional records until it sees their marker, then delivers them or drops them. The markers take up offsets too, which is why offsets in a transactional topic have gaps when you look at the data records only.

```warn header="Consumers must opt in"
The consumer default is `isolation.level=read_uncommitted`. A consumer of a transactional topic that forgets to set `read_committed` sees aborted records as if they were real.
```

## Consume, transform, produce

The reason transactions exist is this loop: read from one topic, compute, write to another. Without transactions it has the same crash window as any consumer: outputs written but input offsets not committed means the inputs are processed again and the outputs **duplicated**.

With a transaction, the outputs **and the input offsets** commit together:

```java
in.subscribe(List.of(IN));
out.initTransactions();
while (true) {
    var batch = in.poll(Duration.ofSeconds(1));
    if (batch.isEmpty()) continue;
    out.beginTransaction();
    var offsets = new HashMap<TopicPartition, OffsetAndMetadata>();
    for (var r : batch) {
        out.send(new ProducerRecord<>(OUT, r.key(), r.value() + " enriched"));
        offsets.put(new TopicPartition(r.topic(), r.partition()), new OffsetAndMetadata(r.offset() + 1));
    }
    out.sendOffsetsToTransaction(offsets, in.groupMetadata());   // input offsets join the transaction
    out.commitTransaction();                                     // outputs + offsets, or neither
}
```

`in` is a consumer with `enable.auto.commit=false` and `isolation.level=read_committed`; `out` is a producer with a `transactional.id`. If the process dies mid-batch, the transaction is never committed: its output records stay invisible to `read_committed` readers, and the input offsets don't advance, so the batch is redone.

We measured it with 1,000 input records, batches of 100, and a crash after 450 outputs, once without transactions (flush, then `commitSync` the input offsets) and once with them. A `read_committed` reader then counted the output topic. The first task turns the loop above into that complete program.

```
plain:         records written 1050, visible 1050, distinct 1000
transactional: records written 1050, visible 1000, distinct 1000
```

Both runs wrote 1,050 records: the crashed batch was redone either way. Without transactions, all 1,050 are visible, 50 of them duplicates. With transactions, the 50 from the crashed batch belong to a transaction that was never committed; when the restarted producer called `initTransactions()` with the same id, the broker aborted it. Readers see exactly 1,000.

## Zombie fencing

What if the old instance isn't dead, only paused (a long garbage collection, a network partition), and wakes up after its replacement has started? That's the "zombie" problem from [Process pauses and fencing](info:process-pauses-fencing), and transactions solve it the same way: with an epoch.

Each `initTransactions()` for a `transactional.id` bumps that id's **producer epoch**. The broker rejects writes and commits from any older epoch:

```java
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.serialization.StringSerializer;
import java.util.Map;

public class Zombie {
    static KafkaProducer<String, String> instance() {
        var p = new KafkaProducer<String, String>(Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "transactional.id", "enricher-0",          // the same id: "the same logical worker"
                "key.serializer", StringSerializer.class,
                "value.serializer", StringSerializer.class));
        p.initTransactions();
        return p;
    }

    public static void main(String[] args) throws Exception {
        var old = instance();
        old.beginTransaction();
        old.send(new ProducerRecord<>("orders", "from the old instance")).get();

        var replacement = instance();                       // e.g. started after old looked dead
        System.out.println("replacement initialized");

        try {
            old.commitTransaction();
        } catch (Exception e) {
            System.out.println("old instance: " + e.getClass().getSimpleName());
        }
        old.close();
        replacement.close();
    }
}
```

```
replacement initialized
old instance: ProducerFencedException
```

The replacement's `initTransactions()` aborted the old instance's open transaction and fenced it out. For this to work, the `transactional.id` must be **stable**: the same logical worker uses the same id across restarts, for example `enricher-` plus the input partition it handles or a fixed instance number. A random id per start fences nothing.

## What exactly-once does not cover

Kafka's exactly-once semantics cover **reads and writes of Kafka topics**. If your consumer also sends an email, charges a card or writes to a database, those effects are outside the transaction. A crash after the email and before `commitTransaction()` redoes the batch and sends the email again.

So the rule from [Delivery semantics](info:delivery-semantics) still holds at the edges: **exactly-once is a property of a closed pipeline; the world outside is at-least-once.** Every external effect needs its own idempotency: a key for the payment provider, a dedup table next to the database write.

Transactions also cost something: extra round trips to the transaction coordinator per commit, records held back from `read_committed` consumers until their transaction ends, and one more failure mode to understand. Use them for Kafka-to-Kafka processing; for a consumer that writes to a database, storing the offset with the result is usually simpler.

## What goes wrong

- **Retries with idempotence turned off**, which can duplicate records, or reorder them when several requests are in flight.
- **`acks=1`** on data you care about, losing the latest records when a leader fails.
- **Expecting the broker to deduplicate across application restarts.** It deduplicates per producer session only.
- **External side effects inside a transaction**, assumed to be exactly-once.
- **Forgetting `read_committed`** on consumers of transactional output.
- **A `transactional.id` that changes on every restart**, which disables zombie fencing.

## Summary

- The idempotent producer (the default) numbers records per partition; the broker drops retried batches and rejects gaps. Retries can't duplicate or reorder within one producer's life.
- After a restart the producer id changes, so application-level re-sends need event ids.
- A transaction makes writes to several partitions, plus consumer offsets, atomic. Aborted records stay in the log, marked by control records, and `read_committed` consumers skip them.
- Consume-transform-produce with transactions survived a crash with 1,000 visible outputs instead of 1,050.
- A stable `transactional.id` with epochs fences zombie instances.
- Exactly-once covers Kafka-to-Kafka; side effects outside Kafka still need idempotency.
