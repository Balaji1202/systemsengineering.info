# The transactional outbox

A common handler saves a new record to the database, then calls the analytics service or publishes an event. It can fail halfway: the save succeeded, the second step threw, and now two systems disagree. When the second system is a message broker, this is the **dual-write problem**, and its standard fix, the **transactional outbox**, is one of the most useful patterns in this chapter.

We'll measure the problem, then build the fix end to end in Java: an order service, a relay that publishes to Kafka, and an idempotent consumer. Then we crash all three, over and over, and check that the numbers still add up.

## The dual-write problem

A service must do two things: **change its database** and **publish an event**. They're different systems with no shared transaction, so every order of the two steps has a failure window:

- **Save, then publish.** If the process dies between them, the order exists and **no event is ever published**. Downstream services never hear about it.
- **Publish, then save.** If the process dies between them, an event announces an order that **doesn't exist**.
- **Wrap both in try/catch and "undo".** The undo can fail too, and a crash kills the process before any catch block runs.

Here's the first version, with a 5 percent chance of the process "dying" between the commit and the publish:

```java
for (long id = 1; id <= 1000; id++) {
    insert.setLong(1, id);
    insert.executeUpdate();                                   // 1. save (auto-commit)
    if (ThreadLocalRandom.current().nextDouble() < 0.05) {
        continue;                                             // the process "dies" here
    }
    producer.send(new ProducerRecord<>(topic, String.valueOf(id), "order.placed " + id)).get();  // 2. publish
}
```

Counting orders in the table and records in the topic afterwards:

```
orders in the database: 1000, events published: 952, orders with no event: 48
```

Forty-eight orders exist with no event. Nothing logged an error; the failure is silent. And no retry logic inside the process can fix a crash that kills the process.

## The fix

Write the event into an **outbox table, in the same database transaction** as the business change. Both rows commit together or neither does. A separate process, the **relay**, reads unpublished outbox rows, publishes them to Kafka, and marks them published.

![The transactional outbox](outbox-flow.svg)

The tables, in the `events` database from [Delivery semantics](info:delivery-semantics):

```sql
CREATE TABLE orders (
    id          bigint PRIMARY KEY,
    customer_id bigint NOT NULL,
    total_cents bigint NOT NULL,
    created_at  timestamptz DEFAULT now()
);

CREATE TABLE outbox (
    id           bigserial PRIMARY KEY,           -- also the event id
    aggregate_id bigint NOT NULL,                 -- the Kafka key
    event_type   text NOT NULL,
    payload      jsonb NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
    published_at timestamptz
);
CREATE INDEX outbox_unpublished ON outbox (id) WHERE published_at IS NULL;
```

The **partial index** covers only unpublished rows. The relay only ever asks for those, so the index stays tiny however many published rows pile up (see [Indexes](info:indexes)).

The order service writes both rows in one transaction:

```java
static void placeOrder(Connection db, long orderId, long customerId, long totalCents) throws Exception {
    db.setAutoCommit(false);
    var order = db.prepareStatement("INSERT INTO orders (id, customer_id, total_cents) VALUES (?, ?, ?)");
    order.setLong(1, orderId);
    order.setLong(2, customerId);
    order.setLong(3, totalCents);
    order.executeUpdate();
    var event = db.prepareStatement(
            "INSERT INTO outbox (aggregate_id, event_type, payload) VALUES (?, 'order.placed', ?::jsonb)");
    event.setLong(1, orderId);
    event.setString(2, JSON.writeValueAsString(Map.of(
            "order_id", orderId, "customer_id", customerId, "total_cents", totalCents)));
    event.executeUpdate();
    db.commit();
}
```

(`JSON` is a Jackson `ObjectMapper`.) There's now no state in which the order exists without its event, or the event without its order. If Kafka is down, orders still succeed: events wait in the outbox until it's back.

## The relay

The relay claims a batch of unpublished rows, publishes them, **waits for Kafka's acknowledgements**, then marks them, all inside one database transaction:

```java
var claim = db.prepareStatement("""
        SELECT id, aggregate_id, payload || jsonb_build_object('event_id', id)
          FROM outbox
         WHERE published_at IS NULL
         ORDER BY id
         LIMIT 50
           FOR UPDATE SKIP LOCKED""");
var mark = db.prepareStatement("UPDATE outbox SET published_at = clock_timestamp() WHERE id = ?");
while (running.get()) {
    var acks = new ArrayList<Future<RecordMetadata>>();
    var ids = new ArrayList<Long>();
    try (var rs = claim.executeQuery()) {
        failpoint("relay.beforePublish");
        while (rs.next()) {
            ids.add(rs.getLong(1));
            acks.add(producer.send(new ProducerRecord<>(TOPIC, rs.getString(2), rs.getString(3))));
        }
    }
    if (ids.isEmpty()) {
        db.rollback();
        Thread.sleep(pollMillis);
        continue;
    }
    for (var ack : acks) ack.get(10, TimeUnit.SECONDS);   // published means acknowledged
    failpoint("relay.afterPublish");                       // published, not yet marked
    for (long id : ids) { mark.setLong(1, id); mark.addBatch(); }
    mark.executeBatch();
    db.commit();
}
```

Four details carry the design:

- **`FOR UPDATE SKIP LOCKED`** locks the claimed rows and makes other relays skip them instead of waiting, the same trick as the [job worker](info:job-worker). Several relays can run at once without publishing the same row, and if a relay dies, its transaction rolls back and the rows become claimable again.
- **The event id is the outbox row id**, merged into the payload by the query. It's the same on every publish attempt, so consumers can deduplicate. A fresh random UUID per attempt would defeat them.
- **The key is the order id**, and rows are published in `id` order, so one order's events land in one partition in the order they were written ([Partitions and keys](info:partitions-keys)).
- **Publish first, mark second.** `send` is asynchronous; only `ack.get()` proves the broker has the record. If the relay marked first and crashed before publishing, the event would be lost for good. Publishing first means a crash can only cause a **duplicate**.

The `failpoint` calls are named places where a test can make the code "crash". We'll use them in a moment.

## The outbox is at-least-once

That last point is the catch. If the relay publishes a batch and dies before its `commit`, the rows are still unpublished, and the next relay publishes them again. **The outbox turns silent loss into duplicates**, which is a much better problem, because duplicates can be made harmless and losses can't. The consumer must deduplicate.

## The idempotent consumer

This is the idempotency-key idea from [Reliability patterns](info:reliability-patterns), with the event id as the key and [Delivery semantics](info:delivery-semantics)'s dedup table as the memory. The consumer records each event id in `processed_events` and applies its effect, a running total per customer, in the **same transaction**. Only after that commits does it commit the Kafka offset of **that record**:

```java
for (var rec : consumer.poll(Duration.ofMillis(200))) {
    var event = JSON.readTree(rec.value());
    seen.setLong(1, event.get("event_id").asLong());
    if (seen.executeUpdate() == 0) {                  // INSERT ... ON CONFLICT DO NOTHING
        db.rollback();                                // seen before: skip the effect
    } else {
        effect.setLong(1, event.get("customer_id").asLong());
        effect.setLong(2, event.get("total_cents").asLong());
        effect.executeUpdate();
        failpoint("consumer.beforeDbCommit");
        db.commit();
    }
    failpoint("consumer.afterDbCommit");              // applied, offset not committed
    consumer.commitSync(Map.of(
            new TopicPartition(rec.topic(), rec.partition()),
            new OffsetAndMetadata(rec.offset() + 1)));
}
```

with

```sql
CREATE TABLE processed_events (event_id bigint PRIMARY KEY, processed_at timestamptz DEFAULT clock_timestamp());
CREATE TABLE customer_totals  (customer_id bigint PRIMARY KEY, total_cents bigint NOT NULL);
```

and the effect `INSERT INTO customer_totals ... ON CONFLICT (customer_id) DO UPDATE SET total_cents = customer_totals.total_cents + EXCLUDED.total_cents`. Adding to a total is **not** naturally idempotent, which is exactly why the marker must commit with it.

## Every crash point

With the code in front of us, we can go through each place a process can die and check what happens:

| Crash | State afterwards | Why it's safe |
|---|---|---|
| Order service, before its commit | No order, no outbox row | The transaction rolled back; the client gets an error and can retry |
| Order service, after its commit | Order and outbox row exist | The relay will publish it whenever it next runs |
| Relay, before publishing | Rows still unpublished | The lock is released; the next claim takes them |
| Relay, after publishing, before marking | Published but unmarked | Published again later: a **duplicate**, absorbed by the consumer |
| Consumer, before its database commit | No effect, no marker | The offset wasn't committed; redelivered and applied |
| Consumer, after its database commit, before the offset commit | Effect and marker exist | Redelivered; the marker makes it a no-op |

## Crash it a thousand times

A **failpoint** makes those crashes testable. It's a named line that throws with a configured probability; the code around it treats the exception like a dead process, closing the database connection without committing (so Postgres rolls back, exactly as for a killed process) and the Kafka consumer without committing offsets:

```java
static void failpoint(String name) {
    Double p = failRate.get(name);
    if (p != null && ThreadLocalRandom.current().nextDouble() < p) {
        crashes.computeIfAbsent(name, k -> new AtomicInteger()).incrementAndGet();
        throw new Crash(name);
    }
}
```

The stress test runs two relays and one consumer on a topic with 3 partitions, places 1,000 orders for 50 customers, and crashes the relays after publishing in 20 percent of batches and before publishing in 2 percent, and the consumer before and after its database commit 3 percent of the time each. Then it checks **invariants**: the sum of `customer_totals` must equal the sum of `orders.total_cents`, every event must be processed exactly once, and nothing may be left unpublished. The complete program is the solution to the first task. A typical run:

```
crashes injected: {consumer.afterDbCommit=40, consumer.beforeDbCommit=44, relay.afterPublish=54, relay.beforePublish=16}
delivered 1264, applied 1000, skipped as duplicates 220
sum(orders) = 99491, sum(customer_totals) = 99491, match = true
processed_events: 1000 rows; unpublished outbox rows: 0; took 41.5 s
```

154 crashes. The consumer received 1,264 records for 1,000 orders: 220 duplicates (from relay crashes after publishing and consumer crashes after the database commit) were recognized and skipped, and 44 redeliveries after a crash before the commit were applied for the first time. The totals match to the cent.

```smart header="A simulation, on one broker"
The crashes are exceptions inside one JVM, not killed processes, and the broker is a single node. That tests the logic of every crash window above. It doesn't test broker failover, network partitions or a JVM dying mid-`write`. Run the same test with `kill -9` and a multi-broker cluster before trusting it with money.
```

## The bug the invariant caught

An earlier version of the consumer ended each record with a bare `consumer.commitSync()`. It looks harmless. But `commitSync()` with no arguments commits the consumer's **position**: the offset after the **last record returned by `poll`**, not after the record just handled. `poll` returns up to 500 records. If the consumer crashed while handling record 3 of a batch, it had already committed past records 4 to 500 while handling records 1 and 2; after the restart, they were skipped forever.

The same stress test with that one line changed:

```
crashes injected: {consumer.afterDbCommit=2, consumer.beforeDbCommit=3, relay.afterPublish=44, relay.beforePublish=16}
delivered 131, applied 96, skipped as duplicates 32
sum(orders) = 99491, sum(customer_totals) = 10155, match = false
processed_events: 96 rows; unpublished outbox rows: 0; took 66.6 s
```

Every event was published, yet only 96 of 1,000 orders were ever applied. The consumer sat idle with nothing left to read, and no error anywhere. A test with one record per poll would never have shown it; the **end-to-end invariant** under random crashes did. Commit the offset of the record (or batch) you've actually finished: `rec.offset() + 1`, for that record's partition.

## Latency

The relay polls, so an event waits on average about half a polling interval before it's published. Measuring `processed_events.processed_at - outbox.created_at` for 300 orders, one relay and no crashes, on a laptop:

```
poll every 200 ms: p50 120 ms, p99 229 ms, max 308 ms
poll every 20 ms: p50 22 ms, p99 50 ms, max 102 ms
```

Polling ten times as often cut the median roughly fivefold, at the cost of ten times as many (mostly empty) queries. Two common alternatives avoid the trade-off:

- **`LISTEN`/`NOTIFY`**: the order transaction sends a Postgres notification on commit, and the relay wakes immediately, polling slowly only as a fallback.
- **Change data capture (CDC)**: a tool such as Debezium reads Postgres's [write-ahead log](info:postgres-storage), the same stream replication uses, and publishes outbox inserts to Kafka in commit order, with no polling at all. It's lower latency and no load on the table, and one more system to run.

## Running it in production

- **Monitor the age of the oldest unpublished row.** It's the single best health signal for the relay: it grows when the relay is down, stuck or can't reach Kafka, whatever the traffic. Alert when it's older than a minute or so.
- **Clean up.** Delete or archive published rows after a few days, or the table grows forever.
- **Store the final payload**, including the event id, so a re-publish is byte-for-byte the same event.
- **Keep the business transaction short.** The outbox insert adds one row; don't let it become an excuse to do more inside the transaction.

If you use Spring, [Application events](https://balaji1202.github.io/java.info/events.html) shows `@TransactionalEventListener`, which runs a listener after commit. It narrows the window but doesn't close it: a crash right after the commit still loses the event. The outbox closes it. [Messaging with Kafka](https://balaji1202.github.io/java.info/messaging.html) covers the Spring Kafka side.

## What goes wrong

- **Publishing inside the database transaction**: if the commit then fails, you've announced something that never happened.
- **Marking rows published before Kafka acknowledged them**, or not waiting for the `send` future at all.
- **A new random event id per publish attempt** instead of the stable outbox id.
- **The dedup marker and the effect in separate transactions.**
- **Committing the consumer's whole position** instead of the finished record's offset.
- **An outbox that's never cleaned up**, and no alert on unpublished age.

## Summary

- Writing to a database and publishing to a broker can't be made atomic directly; a crash between them silently lost 48 of 1,000 events.
- The outbox writes the event in the same transaction as the business change; a relay publishes it afterwards.
- The relay claims rows with `FOR UPDATE SKIP LOCKED`, publishes, waits for acknowledgements, then marks. A crash can duplicate, never lose.
- Consumers record the event id and apply the effect in one transaction, then commit that record's offset.
- Under 154 random crashes, 1,000 orders produced exactly 1,000 effects. A bare `commitSync()` broke it, and only the end-to-end invariant noticed.
- Polling interval sets latency; `LISTEN`/`NOTIFY` or CDC remove the trade-off.
