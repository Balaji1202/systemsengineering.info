# Delivery semantics

You know that a form submit can arrive twice: a double click, a retry on a flaky network. You protect against it with disabled buttons and idempotency keys. A message consumer faces the same problem after a crash: *was that record processed or not?* The answer depends on **when** the consumer tells Kafka it's done. The order of two simple steps, "process" and "commit the offset", decides between losing messages and duplicating them, and we measure both.

## The two orders

For each record or batch, a consumer does two things:

1. **Process** it: apply the effect, such as writing to a database or calling an API.
2. **Commit** the offset: tell Kafka the group is done up to here.

A crash can happen between them.

**Commit after processing: at-least-once.** If the consumer crashes after processing but before committing, the next owner resumes from the old committed offset and processes those records **again**. Duplicates are possible; nothing is lost.

**Commit before processing: at-most-once.** If it crashes after committing but before processing, the next owner resumes **after** those records and never processes them. Loss is possible; nothing is duplicated.

![Where a crash lands in each order](delivery-semantics-crash-windows.svg)

## Measure it

The program below writes 1,000 numbered records to a topic with one partition. A consumer with auto-commit disabled reads batches of 100 and "processes" each record by adding its number to a list. After 450 records, it crashes: it throws, and the consumer is closed without committing, just as a dead process would leave it. Then a fresh consumer in the same group resumes and finishes the topic. We run this twice, once per commit order.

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

public class CommitOrder {
    static final String TOPIC = "payments-" + System.currentTimeMillis();
    static final List<Integer> processed = new ArrayList<>();      // stands in for "the effect"

    static KafkaConsumer<String, String> newConsumer(String group) {
        var consumer = new KafkaConsumer<String, String>(Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "group.id", group,
                "auto.offset.reset", "earliest",
                "enable.auto.commit", false,                       // we decide when to commit
                "max.poll.records", 100,
                "key.deserializer", StringDeserializer.class,
                "value.deserializer", StringDeserializer.class));
        consumer.subscribe(List.of(TOPIC));
        return consumer;
    }

    // Returns normally when the topic is drained; throws to simulate a crash.
    static void run(String group, boolean commitFirst, int crashAfter) {
        try (var consumer = newConsumer(group)) {
            int emptyPolls = 0;
            while (emptyPolls < 3) {
                var batch = consumer.poll(Duration.ofSeconds(1));
                if (batch.isEmpty()) { emptyPolls++; continue; }
                if (commitFirst) consumer.commitSync();            // version B: commit, then process
                for (var r : batch) {
                    if (processed.size() == crashAfter) throw new IllegalStateException("crash");
                    processed.add(Integer.parseInt(r.value()));
                }
                if (!commitFirst) consumer.commitSync();           // version A: process, then commit
            }
        }   // close() without commitSync() commits nothing: like a dead process
    }

    static void experiment(String label, boolean commitFirst) {
        processed.clear();
        String group = "payments-" + label;
        try { run(group, commitFirst, 450); } catch (IllegalStateException crash) { }
        run(group, commitFirst, -1);                                // a fresh consumer resumes
        long distinct = processed.stream().distinct().count();
        System.out.printf("%-26s distinct %4d, processed twice %3d, never processed %3d%n",
                label, distinct, processed.size() - distinct, 1000 - distinct);
    }

    public static void main(String[] args) throws Exception {
        try (var admin = Admin.create(Map.<String, Object>of("bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092")))) {
            admin.createTopics(List.of(new NewTopic(TOPIC, 1, (short) 1))).all().get();
        }
        try (var producer = new KafkaProducer<String, String>(Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "key.serializer", StringSerializer.class,
                "value.serializer", StringSerializer.class))) {
            for (int i = 0; i < 1000; i++) producer.send(new ProducerRecord<>(TOPIC, String.valueOf(i)));
        }
        experiment("commit after processing:", false);
        experiment("commit before processing:", true);
    }
}
```

`commitSync()` with no arguments commits the consumer's current position: the offset after the last record that `poll` returned.

```
commit after processing:   distinct 1000, processed twice  50, never processed   0
commit before processing:  distinct  950, processed twice   0, never processed  50
```

The same crash, the same batch, opposite failures.

- **Commit after**: the batch in progress, records 400 to 499, hadn't been committed. The new consumer started again at 400, so records 400 to 449 were processed twice: 50 duplicates.
- **Commit before**: the offset past the whole batch, 500, was committed before processing began. The new consumer started at 500, so records 450 to 499 were never processed: 50 lost, silently.

The number 50 isn't special. Duplicates or losses after a crash are bounded by **how much work happens between commits**. Committing after every record makes the window one record, at the cost of a write to `__consumer_offsets` per record; committing every batch or every few seconds is cheaper and widens the window. Choose based on how expensive one duplicate is.

## Which one is right?

- **At-most-once** suits data where losing an occasional record is acceptable and a duplicate is worse: sampled metrics, best-effort notifications.
- **At-least-once** is the practical default, because losing data is usually worse than handling it twice, **provided processing is idempotent**.
- **Exactly-once** across independent systems is not something a broker can give you on its own. What real systems achieve is **effectively-once**: at-least-once delivery, plus processing where a duplicate has no extra effect.

This is the "outcome unknown" problem from [Unreliable networks](info:unreliable-networks) in a new place: after a crash you don't know whether the effect happened. Idempotency makes the uncertainty harmless. For every consumer, ask: *if every record were delivered twice, what would break?*

## Making duplicates harmless

Pick the technique that fits the effect. The first three use Postgres; create a database for this chapter in the `se-postgres` container from [Setup](info:setup):

```bash
docker exec se-postgres createdb -U postgres events
```

The Java examples connect to `jdbc:postgresql://localhost:5432/events` as `postgres` (or to the `DB_URL` environment variable, if you set it, as in Part 1), read the password from the `PGPASSWORD` environment variable, and need the JDBC driver on the classpath:

```xml
<dependency>
    <groupId>org.postgresql</groupId>
    <artifactId>postgresql</artifactId>
    <version>42.7.15</version>
</dependency>
```

**1. Naturally idempotent writes.** `UPDATE accounts SET email = ?`, `INSERT ... ON CONFLICT DO NOTHING`, an HTTP `PUT` of a whole object. Doing them twice is the same as doing them once.

**2. A deduplication table** in the **same database transaction** as the effect, with a unique key on the event id:

```sql
BEGIN;
INSERT INTO processed_events (event_id) VALUES ($1);     -- unique violation if already processed
UPDATE balances SET cents = cents + $2 WHERE account_id = $3;
COMMIT;
```

If the insert conflicts, skip the event. The effect and the "seen" marker commit together, so there's no moment where one exists without the other. This is the same idea as the idempotency keys in [Reliability patterns](info:reliability-patterns), with the event id as the key.

**3. Store the offset with the result.** Write the effect **and** the consumer's next offset in one database transaction, and on startup `seek` to the stored offset instead of trusting Kafka's committed offset. A crash either happens before the commit (neither changed, so the batch is redone) or after it (both changed, so it's skipped). That gives exactly-once *into that database* with no dedup table. The second task builds it.

**4. Versioned updates.** Apply an event only if its version is newer than the stored one: `UPDATE products SET price = $1, version = $2 WHERE id = $3 AND version < $2`. Repeats and stale reorderings both become no-ops. It's [optimistic locking](https://balaji1202.github.io/java.info/optimistic-locking.html) applied to events.

For effects outside your database, such as charging a card or sending an email, pass an idempotency key derived from the event id to the external service, if it supports one. If it doesn't, record "about to send" and "sent" around the call and accept that a crash between them leaves a small window to reconcile.

## Auto-commit is a trap

By default, `enable.auto.commit` is `true`: the client commits the offsets returned by `poll` periodically (every 5 seconds), in the background of later `poll` calls. It isn't tied to your processing. If you hand records to another thread, or process slowly, it can commit offsets for records you haven't finished (loss) or lag behind what you have (duplicates). The mix after a crash is unpredictable.

```warn header="Disable auto-commit for anything that matters"
Set `enable.auto.commit=false` and commit explicitly, after the effect is durable. Auto-commit is fine for a dashboard that can tolerate a few lost or doubled records; it's wrong for money, inventory or anything you'd have to explain.
```

## What goes wrong

- **Auto-commit** on a consumer with real side effects.
- **Committing before an asynchronous step finishes**, for example after handing records to a thread pool; a crash loses whatever was in the pool.
- **Non-idempotent effects** (emails, charges, counters) behind at-least-once delivery.
- **A dedup table in a different database** from the effect, which reintroduces the window between them.
- **Forgetting duplicates from the producer side**: retries and republishing create them too. The next two articles cover [the producer](info:idempotent-producers) and [the outbox](info:outbox).

## Summary

- Commit after processing gives at-least-once (duplicates possible); commit before gives at-most-once (loss possible). We measured 50 duplicates versus 50 lost for the same crash.
- After a crash, the damage is bounded by the work done since the last commit.
- At-least-once with idempotent processing gives effectively-once results; that's the practical default.
- Idempotency techniques: naturally idempotent writes, a dedup table in the same transaction, storing the offset with the result, versioned updates.
- Turn off auto-commit and commit after the effect is durable.
