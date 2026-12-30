deep: true

---

# A restart-safe streaming aggregation

This is a deep dive: it builds the windowed count from [Stream processing](info:stream-processing) as a real Kafka consumer. You can skip it and continue with [Shipping behind a flag](info:ship-behind-a-flag).

A dashboard showing "clicks per minute" must keep showing the right numbers when the process behind it restarts, redeploys or crashes. A stream processor must save its work so a restart doesn't lose it, with one twist: its **state** (the counts) and its **position** (how far it has read) must be saved **together**, or a restart either double counts or loses events. We'll build that consumer and check it by crashing it.

## The design

A consumer reads click events from a topic with one partition. Each event carries its **event time**. The consumer computes **per-minute counts by event time** with 30 seconds of allowed lateness and writes them to Postgres.

The key decision: store the counts, the late-event counter, the next offset and the watermark **in one database transaction**, and ignore Kafka's committed offsets. This is the "store the offset with the result" technique from [Delivery semantics](info:delivery-semantics). A crash can only land before the commit, when nothing changed and the batch is redone, or after it, when everything changed and the batch is skipped. That makes the pipeline **exactly-once into Postgres**.

```sql
CREATE TABLE win_counts (window_start int PRIMARY KEY, n int NOT NULL);
CREATE TABLE win_state (id int PRIMARY KEY, next_offset bigint NOT NULL,
                        watermark double precision NOT NULL, late int NOT NULL);
INSERT INTO win_state VALUES (1, 0, '-Infinity', 0);
```

The watermark is saved too. After a restart the consumer must know which windows had already closed; without it, a restarted consumer would reopen closed windows and accept events an uninterrupted run would have dropped, giving different results.

## The consumer

```java
// Consume until the topic is drained. crashAfter >= 0 simulates a crash after that many events.
static void run(int crashAfter) throws Exception {
    try (Connection db = connect();
         var consumer = new KafkaConsumer<String, String>(Map.of(
                 "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                 "enable.auto.commit", false,
                 "max.poll.records", 500,
                 "key.deserializer", StringDeserializer.class,
                 "value.deserializer", StringDeserializer.class))) {
        db.setAutoCommit(false);
        var tp = new TopicPartition(TOPIC, 0);
        consumer.assign(List.of(tp));

        // 1. Where were we? Position and watermark live in the database.
        long nextOffset;
        double watermark;
        try (var rs = db.createStatement().executeQuery("SELECT next_offset, watermark FROM win_state WHERE id = 1")) {
            rs.next();
            nextOffset = rs.getLong(1);
            watermark = rs.getDouble(2);
        }
        consumer.seek(tp, nextOffset);

        var upsert = db.prepareStatement("""
                INSERT INTO win_counts (window_start, n) VALUES (?, ?)
                ON CONFLICT (window_start) DO UPDATE SET n = win_counts.n + EXCLUDED.n""");
        var saveState = db.prepareStatement(
                "UPDATE win_state SET next_offset = ?, watermark = ?, late = late + ? WHERE id = 1");

        int emptyPolls = 0;
        while (emptyPolls < 3) {
            var batch = consumer.poll(Duration.ofSeconds(1));
            if (batch.isEmpty()) { emptyPolls++; continue; }

            // 2. Count the batch in memory.
            var counts = new TreeMap<Integer, Integer>();
            int late = 0;
            for (var r : batch) {
                if (handled == crashAfter) throw new IllegalStateException("crash");
                handled++;
                double eventTime = Double.parseDouble(r.value());
                watermark = Math.max(watermark, eventTime - ALLOWED_LATENESS);
                int window = (int) (eventTime / 60) * 60;
                if (window + 60 <= watermark) late++;               // its window has closed
                else counts.merge(window, 1, Integer::sum);
                nextOffset = r.offset() + 1;
            }

            // 3. Results, late count, offset and watermark: one transaction.
            for (var e : counts.entrySet()) {
                upsert.setInt(1, e.getKey());
                upsert.setInt(2, e.getValue());
                upsert.addBatch();
            }
            upsert.executeBatch();
            saveState.setLong(1, nextOffset);
            saveState.setDouble(2, watermark);
            saveState.setInt(3, late);
            saveState.executeUpdate();
            db.commit();
        }
    }
}
```

Three steps per batch: read the saved position and watermark once at startup and `seek`; count the batch in memory, applying the watermark rule from [Stream processing](info:stream-processing); then write everything in one transaction. The upsert adds the batch's counts to whatever a window already has, so a window can receive events across many batches.

Adding is not idempotent on its own; it's safe here only because the offset moves in the same transaction. If you split those two writes, a crash between them would double count the batch.

## The experiment

The `main` method (the full program is the solution to the first task) produces the 20,000 events from the previous article's simulation into the topic in **arrival order**, each record's value being its event time in seconds. Then it runs the consumer, crashes it after 7,250 events, which is in the middle of a batch, and starts a fresh consumer that resumes from the database:

```
crashed after handling 7250 events
handled 20250 events in total; 20,000 were produced
minute | true | counted | difference
     0 | 2053 |    1957 | -96
     1 | 1969 |    1848 | -121
     2 | 2020 |    1917 | -103
     3 | 2077 |    1973 | -104
counted 19063 + late 937 = 20000
```

Two separate facts to read from this.

**Correctness across the crash.** The consumer handled 20,250 events: the 250 from the half-finished batch were counted in memory, rolled back with the transaction, and handled again after the restart. Yet the counted events plus the late events add up to exactly 20,000. Nothing was lost or counted twice. The 937 late events are exactly what the uninterrupted simulation in the previous article dropped at 30 seconds of allowed lateness: the restart didn't change the result at all.

**Accuracy from the lateness setting.** Each minute is about 5 percent short of the truth. That's not a bug; it's the 30-second allowance doing what we told it to, and it's **measured**: `late` says exactly how many events were dropped. Two minutes of allowed lateness would bring the error near 1 percent, and delay every result by two minutes.

## Going further

- **Corrections instead of drops.** Apply late events to their (closed) window and re-emit it, so downstream readers upsert by window.
- **Several partitions.** Each partition gets its own row in `win_state` (offset and watermark); the windows close on the **minimum** watermark across partitions. With a consumer group, load and save those rows in a `ConsumerRebalanceListener`.
- **Output to Kafka instead of Postgres.** Write results with a transactional producer and `sendOffsetsToTransaction`, as in [Idempotent producers and transactions](info:idempotent-producers).
- **State in memory with checkpoints.** For high volume, keep counts in memory and checkpoint state plus offsets every few seconds; after a crash, reload the checkpoint and replay from its offset. That's what stream processing frameworks do.

## What goes wrong

- **State and offsets saved separately**, so a crash between the two double counts or loses a batch.
- **State only in memory**, gone on restart.
- **Late events dropped without a counter.**
- **A watermark that jumps ahead** because one event has a wildly wrong timestamp (a device whose clock is a year ahead), closing every window and dropping everything after it as late. The second task defends against it.
- **Corrections downstream systems can't apply**, because they append instead of upserting.

## Summary

- A streaming aggregation must save its state and its input position atomically; here, counts, late counter, offset and watermark commit in one Postgres transaction.
- On startup, read the saved offset and `seek`; Kafka's committed offsets aren't used.
- After a mid-batch crash, 250 events were handled twice, yet counted plus late equaled exactly 20,000, matching an uninterrupted run.
- The 5 percent shortfall came from the allowed lateness, and the late counter measured it.
- Persist the watermark too, and guard it against absurd timestamps.
