# The log abstraction

In an event-driven system, parts announce what happened and other parts react to it. The benefits: the parts know nothing about each other, and you can add a new reaction without touching the old ones. The costs: it's hard to trace what happened after one event, reactions run in surprising orders, and one that fails halfway can leave state half-updated.

Backend event-driven systems keep those events in a **durable log** rather than an in-memory queue. This chapter is about that log: what it is, how Kafka implements it, and the patterns built on top of it. We start with the idea, then run a real broker and look at its files on disk.

## Events, commands and queries

Instead of the order service calling the invoicing service directly ("create the invoice now and tell me the result"), it **publishes an event**, "an order was placed", to a log. Any number of services subscribe and react in their own time. The publisher doesn't know who listens.

Three kinds of messages travel between services, and mixing them up is a common design error:

- A **command** asks for something to be done: `ChargeCard`. It has one recipient, and the recipient may refuse.
- An **event** states that something **already happened**: `OrderPlaced`. It's a fact in the past tense. Nobody can refuse it, and anyone may listen.
- A **query** asks for information: "what's the status of order 4821?"

Name events in the past tense and put facts in them, not instructions. If your "event" tells another service what to do, you've built a remote procedure call with extra steps.

What publishing events buys you:

- **Decoupling in time.** The invoicing service can be down for an hour and catch up afterwards.
- **Decoupling in knowledge.** A new consumer (fraud checks, analytics, a search index) needs no change to the producer.
- **Absorbing spikes.** The log is a buffer that consumers drain at their own pace, the same idea as in [Message queues](info:message-queues).
- **History.** The log can be re-read to rebuild a service or recover from a bug.

What it costs, and these are the parts people underestimate:

- **Eventual consistency.** Other services learn about the order a moment later, not at once.
- **Harder debugging.** A request becomes a chain of events across services, with no single stack trace.
- **Duplicates and reordering**, which you must design for (see [Delivery semantics](info:delivery-semantics)).
- **A broker to operate.**
- **Contracts that live a long time.** An event's shape is a public API whose consumers you may not know.

That last point deserves a rule: **an event is a commitment**. Once it's published you can't take it back, you can't easily change its shape, and other teams will build on it. Design events like public APIs: owned by a team, versioned, documented. Put in what consumers need to act without calling you back, and don't publish your internal table rows as events. [Event schemas](info:event-schemas) goes into the details.

```smart header="When not to use events"
Events are a poor fit when the caller needs an immediate, consistent answer ("is this username free?", "is this item in stock right now?"), or when one service calls another simply and reliably and nobody else cares. A synchronous call is simpler, and simple wins until it doesn't.
```

## What a log is

A **log** is an append-only, totally ordered sequence of records. Each record gets a sequential number, its **offset**. Records are never modified. Readers keep their own position and read forward.

That's all, and it's enough to have strong consequences:

- **Writes are appends to the end**, the fastest thing a disk does.
- **Readers are independent.** Each one tracks its own offset; a slow reader doesn't slow down a fast one.
- **Replay is free.** Set your offset back and read again.
- **Order is defined.** Every reader sees the records in the same order.

Logs are everywhere. Git history is an append-only log of commits; Postgres writes every change to its [write-ahead log](info:postgres-storage) before touching the tables; and [Raft](info:raft) is a protocol for keeping copies of a log in agreement.

Here's a whole log in about 50 lines of Java. It appends length-prefixed records to a file and keeps an in-memory index from offset to file position:

```java
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import static java.nio.file.StandardOpenOption.*;

public class TinyLog implements AutoCloseable {
    private final FileChannel file;
    private final List<Long> positions = new ArrayList<>();   // offset -> byte position in the file

    TinyLog(Path path) throws IOException {
        file = FileChannel.open(path, CREATE, READ, WRITE, TRUNCATE_EXISTING);
    }

    // Append a record at the end and return its offset. Records are never changed.
    long append(String value) throws IOException {
        byte[] bytes = value.getBytes(StandardCharsets.UTF_8);
        ByteBuffer buf = ByteBuffer.allocate(4 + bytes.length).putInt(bytes.length).put(bytes).flip();
        long position = file.size();
        file.write(buf, position);
        positions.add(position);
        return positions.size() - 1;
    }

    // Read the record at an offset. Any reader can read any offset, any number of times.
    String read(long offset) throws IOException {
        long position = positions.get((int) offset);
        ByteBuffer len = ByteBuffer.allocate(4);
        file.read(len, position);
        ByteBuffer data = ByteBuffer.allocate(len.flip().getInt());
        file.read(data, position + 4);
        return new String(data.array(), StandardCharsets.UTF_8);
    }

    long endOffset() { return positions.size(); }

    public void close() throws IOException { file.close(); }

    public static void main(String[] args) throws IOException {
        try (var log = new TinyLog(Files.createTempFile("orders", ".log"))) {
            log.append("OrderPlaced 4821");
            log.append("OrderPaid 4821");
            log.append("OrderPlaced 4822");
            log.append("OrderShipped 4821");

            long invoicing = 0;          // each reader keeps its own position
            long analytics = 2;
            while (invoicing < log.endOffset()) {
                System.out.println("invoicing reads " + invoicing + ": " + log.read(invoicing++));
            }
            System.out.println("analytics reads " + analytics + ": " + log.read(analytics));
            System.out.println("replay offset 0: " + log.read(0));
        }
    }
}
```

```bash
java TinyLog.java
```

```
invoicing reads 0: OrderPlaced 4821
invoicing reads 1: OrderPaid 4821
invoicing reads 2: OrderPlaced 4822
invoicing reads 3: OrderShipped 4821
analytics reads 2: OrderPlaced 4822
replay offset 0: OrderPlaced 4821
```

Two readers, two positions, one file. Reading changed nothing, so reading offset 0 again returns the same record. Kafka is this idea made durable, replicated and fast.

![A log with two readers at different offsets](log-abstraction-readers.svg)

## Kafka's structure

- A **topic** is a named log, such as `orders`. It's split into **partitions**. Each partition is an independent ordered log, stored as a series of **segment** files. Ordering is guaranteed **within a partition**, not across the topic. [Partitions and keys](info:partitions-keys) explains how a record picks its partition.
- A **producer** appends records to a partition. A **consumer** reads a partition from an offset.
- Records are kept for a **retention** period or size (seven days by default), **not deleted when read**. This is the big difference from a classic queue.
- Each partition has a **leader** broker and optionally **follower replicas** that copy the leader's log, the same idea as in [Replication](info:replication). The **in-sync replicas** (ISR) decide when a write is durable.

## Run Kafka

Start a single Kafka node in Docker, next to the `se-postgres` container from [Setup](info:setup). Kafka 4 runs without ZooKeeper, in **KRaft** mode:

```bash
docker run -d --name se-kafka -p 127.0.0.1:9092:9092 \
  -e KAFKA_NODE_ID=1 -e KAFKA_PROCESS_ROLES=broker,controller \
  -e KAFKA_LISTENERS=PLAINTEXT://:9092,CONTROLLER://:9093 \
  -e KAFKA_ADVERTISED_LISTENERS=PLAINTEXT://localhost:9092 \
  -e KAFKA_CONTROLLER_LISTENER_NAMES=CONTROLLER \
  -e KAFKA_LISTENER_SECURITY_PROTOCOL_MAP=CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT \
  -e KAFKA_CONTROLLER_QUORUM_VOTERS=1@localhost:9093 \
  -e KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR=1 \
  -e KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR=1 \
  -e KAFKA_TRANSACTION_STATE_LOG_MIN_ISR=1 \
  -e KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS=0 \
  apache/kafka:4.4.0
```

The variables make one process act as both broker and controller, and set Kafka's internal topics to one replica, since there's only one machine. Keep this container running for the whole chapter. The Kafka command-line tools live inside it, in `/opt/kafka/bin`. Create a topic with three partitions:

```bash
docker exec se-kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 \
  --create --topic orders --partitions 3 --replication-factor 1
```

```smart header="KRaft is Raft"
Kafka needs to agree on which broker leads which partition and which topics exist. Older versions used ZooKeeper for this. Kafka 4 uses **KRaft**: a small group of controllers runs Raft to replicate a metadata log, the `__cluster_metadata` topic. When Kafka's documentation talks about controller elections, it means the [Raft](info:raft) elections you already know.
```

## A producer in Java

The examples in this chapter use the official Java client. In a Maven project:

```xml
<dependency>
    <groupId>org.apache.kafka</groupId>
    <artifactId>kafka-clients</artifactId>
    <version>4.4.0</version>
</dependency>
<dependency>
    <groupId>org.slf4j</groupId>
    <artifactId>slf4j-simple</artifactId>
    <version>2.0.17</version>
</dependency>
```

To run single-file examples with `java File.java`, copy the jars into a folder (`mvn dependency:copy-dependencies -DoutputDirectory=lib`) and pass it on the classpath. See [Maven](https://balaji1202.github.io/java.info/maven.html) if that's new.

Send 1,000 records to `orders`:

```java
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.clients.producer.RecordMetadata;
import org.apache.kafka.common.serialization.StringSerializer;
import java.util.Map;

public class FirstProducer {
    public static void main(String[] args) throws Exception {
        Map<String, Object> config = Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "key.serializer", StringSerializer.class,
                "value.serializer", StringSerializer.class);

        try (var producer = new KafkaProducer<String, String>(config)) {
            for (int i = 0; i < 1000; i++) {
                var record = new ProducerRecord<String, String>("orders", "OrderPlaced " + i);
                var future = producer.send(record);          // asynchronous: returns at once
                if (i < 3) {
                    RecordMetadata meta = future.get();        // wait for the broker's answer
                    System.out.printf("partition %d, offset %d%n", meta.partition(), meta.offset());
                }
            }
        }   // close() flushes everything still in flight
        System.out.println("sent 1000 records");
    }
}
```

```bash
java -cp "lib/*" -Dorg.slf4j.simpleLogger.defaultLogLevel=warn FirstProducer.java
```

```
partition 1, offset 0
partition 1, offset 1
partition 1, offset 2
sent 1000 records
```

`send` returns a `Future` immediately; the record is buffered and sent in a batch with others. Only `future.get()` tells you the broker has it. Your partition number may differ: these records have no key, so the producer picks a partition itself. The commands below use partition 1; put your number in its place. (The `-D` flag quiets the client's logging; the rest of the chapter assumes it.)

The broker address comes from the `BOOTSTRAP_SERVERS` environment variable, with `localhost:9092` as the default, the same way `DB_URL` works in [SQL from Java](info:sql-from-java). Every program in this chapter reads it like that, so if your Kafka listens elsewhere, set the variable once.

## Look at the files

Kafka's storage is plain files. List the partition directory inside the container:

```bash
docker exec se-kafka ls -l /tmp/kafka-logs/orders-1
```

```
-rw-r--r-- 1 appuser appuser 10485760 Dec 30 04:11 00000000000000000000.index
-rw-r--r-- 1 appuser appuser    23064 Dec 30 04:11 00000000000000000000.log
-rw-r--r-- 1 appuser appuser 10485756 Dec 30 04:11 00000000000000000000.timeindex
-rw-r--r-- 1 appuser appuser        8 Dec 30 04:11 leader-epoch-checkpoint
-rw-r--r-- 1 appuser appuser       43 Dec 30 04:11 partition.metadata
```

The `.log` file holds the records. Its name is the **base offset** of the segment, here 0; when a segment reaches `segment.bytes` (1 GiB by default), Kafka starts a new one named after its first offset. The `.index` maps offsets to byte positions, like `positions` in `TinyLog`, but **sparse**: one entry every few kilobytes, then a short scan. The `.timeindex` maps timestamps to offsets. (The index files are preallocated, which is why they look large.)

Kafka ships a tool to decode a segment:

```bash
docker exec se-kafka /opt/kafka/bin/kafka-dump-log.sh --print-data-log \
  --files /tmp/kafka-logs/orders-1/00000000000000000000.log
```

Trimmed:

```
baseOffset: 0 lastOffset: 0 count: 1 baseSequence: 0 lastSequence: 0 producerId: 0 producerEpoch: 0 ...
| offset: 0 CreateTime: 1798603917955 keySize: -1 valueSize: 13 sequence: 0 payload: OrderPlaced 0
...
baseOffset: 3 lastOffset: 719 count: 717 baseSequence: 3 lastSequence: 719 producerId: 0 ... size: 16384
| offset: 3 CreateTime: 1798603918094 keySize: -1 valueSize: 13 sequence: 3 payload: OrderPlaced 3
| offset: 4 CreateTime: 1798603918094 keySize: -1 valueSize: 13 sequence: 4 payload: OrderPlaced 4
```

Records are stored in **batches**. The first three were sent one at a time, because we waited on each future; after that the producer filled a 16 KB batch with 717 records and sent it in one request. (Batch sizes depend on timing, so your counts will differ.) Each record has an offset, a timestamp, and key and value sizes (`keySize: -1` means no key). Each batch also carries a **producerId** and **sequence numbers**; the broker uses them to drop duplicates when a producer retries, as [Idempotent producers and transactions](info:idempotent-producers) shows.

If this reminds you of [Storage engines](info:storage-engines), it should: immutable segments written sequentially, plus a sparse index to find things fast.

## Replay

Read partition 1 starting at offset 500 with the console consumer:

```bash
docker exec se-kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 \
  --topic orders --partition 1 --offset 500 --max-messages 3
```

```
OrderPlaced 500
OrderPlaced 501
OrderPlaced 502
Processed a total of 3 messages
```

Run it again and you get the same three records. Reading is not consuming. The records stay until retention removes them:

```bash
docker exec se-kafka /opt/kafka/bin/kafka-configs.sh --bootstrap-server localhost:9092 \
  --describe --entity-type topics --entity-name orders --all | grep retention
```

```
  retention.bytes=-1 ...
  retention.ms=604800000 ...
```

604,800,000 ms is seven days; `retention.bytes=-1` means no size limit. When the newest record in a segment is older than the retention period, Kafka deletes the whole segment file. Retention works on segments, not single records.

## Why Kafka is fast

- **Sequential I/O.** Appends and sequential reads are what disks and the operating system's read-ahead handle best.
- **The OS page cache.** Recently written data is read from memory without Kafka keeping its own cache.
- **Batching.** As the dump showed, one request carries hundreds of records.
- **Zero-copy.** The broker can send bytes from the page cache to the network socket without copying them through the JVM.
- **Partitions.** Different partitions live on different brokers and are read by different consumers in parallel.

## Log or queue?

| | Classic queue (RabbitMQ, SQS) | Log (Kafka, Redis Streams) |
|---|---|---|
| After a message is read | Removed once acknowledged | Kept until retention expires |
| Consumers | Compete for messages | Each group has its own position; any number of groups |
| Replay | Not possible | Reset the offset |
| Ordering | Per queue | Per partition |
| Best for | Task distribution | Event streams, many readers, replay, high throughput |

Pick a queue for "do this job once". Pick a log when several systems need the same events, or when you need to replay history.

## What goes wrong

- **Treating Kafka like a queue**, then being surprised that messages don't disappear and can be read again.
- **Retention too short.** A consumer that's down for a long weekend comes back to find its data deleted.
- **Disk full**, because retention is generous and one topic is huge.
- **Huge messages.** Put a large payload in object storage and send a reference to it.
- **One partition for a busy topic**, so one consumer must read everything.

## Summary

- An event is a fact in the past tense; a command asks for something and can be refused. Publishing an event is a commitment, like publishing an API.
- A log is append-only and ordered; records have offsets and are never changed. Readers keep their own positions and can replay.
- A Kafka topic is a set of partitions; each partition is a log of segment files with a sparse index. Order holds within a partition only.
- Records are kept for a retention period, not deleted when read.
- Kafka is fast because of sequential I/O, the page cache, batching, zero-copy and partitioning.
- Use a queue for one-time jobs, a log for shared event streams and replay.
