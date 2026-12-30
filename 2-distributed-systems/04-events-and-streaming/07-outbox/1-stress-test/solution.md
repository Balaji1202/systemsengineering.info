Besides `kafka-clients` and the Postgres driver, this needs Jackson (`com.fasterxml.jackson.core:jackson-databind:2.23.1`) on the classpath.

```java
import com.fasterxml.jackson.databind.ObjectMapper;
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.consumer.OffsetAndMetadata;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.clients.producer.RecordMetadata;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;

public class OutboxDemo {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/events");
    static final String TOPIC = "order-events-" + System.currentTimeMillis();
    static final ObjectMapper JSON = new ObjectMapper();
    static final AtomicBoolean running = new AtomicBoolean(true);
    static boolean buggyCommit = false;
    static long pollMillis = 200;

    // ---- failpoints: a named line that can be told to "crash" ----
    static class Crash extends RuntimeException {
        Crash(String where) { super("crash at " + where); }
    }
    static final Map<String, Double> failRate = new ConcurrentHashMap<>();
    static final Map<String, AtomicInteger> crashes = new ConcurrentSkipListMap<>();

    static void failpoint(String name) {
        Double p = failRate.get(name);
        if (p != null && ThreadLocalRandom.current().nextDouble() < p) {
            crashes.computeIfAbsent(name, k -> new AtomicInteger()).incrementAndGet();
            throw new Crash(name);
        }
    }

    static Connection connect() throws SQLException {
        return DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"));
    }

    // ---- the order service: the order and its event in one transaction ----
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

    // ---- the relay: claim, publish, wait for acks, mark, commit ----
    static void relay(String name) {
        while (running.get()) {
            try (Connection db = connect();
                 var producer = new KafkaProducer<String, String>(Map.of(
                         "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                         "acks", "all",
                         "enable.idempotence", false,         // so the duplicates below are ours to handle
                         "key.serializer", StringSerializer.class,
                         "value.serializer", StringSerializer.class))) {
                db.setAutoCommit(false);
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
            } catch (Crash c) {
                // the connection closes without a commit: the claimed rows are released, unmarked
            } catch (Exception e) {
                if (running.get()) System.out.println(name + ": " + e);
            }
        }
    }

    // ---- the consumer: dedup marker and effect in one transaction, then the offset ----
    static final AtomicInteger delivered = new AtomicInteger(), applied = new AtomicInteger(), skipped = new AtomicInteger();

    static void consumer() {
        while (running.get()) {
            try (Connection db = connect();
                 var consumer = new KafkaConsumer<String, String>(Map.of(
                         "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                         "group.id", "customer-totals",
                         "group.protocol", "consumer",
                         "auto.offset.reset", "earliest",
                         "enable.auto.commit", false,
                         "key.deserializer", StringDeserializer.class,
                         "value.deserializer", StringDeserializer.class))) {
                db.setAutoCommit(false);
                consumer.subscribe(List.of(TOPIC));
                var seen = db.prepareStatement(
                        "INSERT INTO processed_events (event_id) VALUES (?) ON CONFLICT DO NOTHING");
                var effect = db.prepareStatement("""
                        INSERT INTO customer_totals (customer_id, total_cents) VALUES (?, ?)
                        ON CONFLICT (customer_id)
                        DO UPDATE SET total_cents = customer_totals.total_cents + EXCLUDED.total_cents""");
                while (running.get()) {
                    for (var rec : consumer.poll(Duration.ofMillis(200))) {
                        delivered.incrementAndGet();
                        var event = JSON.readTree(rec.value());
                        seen.setLong(1, event.get("event_id").asLong());
                        if (seen.executeUpdate() == 0) {
                            db.rollback();                       // seen before: skip the effect
                            skipped.incrementAndGet();
                        } else {
                            effect.setLong(1, event.get("customer_id").asLong());
                            effect.setLong(2, event.get("total_cents").asLong());
                            effect.executeUpdate();
                            failpoint("consumer.beforeDbCommit");
                            db.commit();
                            applied.incrementAndGet();
                        }
                        failpoint("consumer.afterDbCommit");     // applied, offset not committed
                        if (buggyCommit) {
                            consumer.commitSync();               // BUG: commits the whole poll
                        } else {
                            consumer.commitSync(Map.of(
                                    new TopicPartition(rec.topic(), rec.partition()),
                                    new OffsetAndMetadata(rec.offset() + 1)));
                        }
                    }
                }
            } catch (Crash c) {
                // the consumer closes without committing; the group hands its partitions on
            } catch (Exception e) {
                if (running.get()) System.out.println("consumer: " + e);
            }
        }
    }

    static long single(Connection db, String sql) throws SQLException {
        try (var rs = db.createStatement().executeQuery(sql)) { rs.next(); return rs.getLong(1); }
    }

    static void latency(long poll) throws Exception {
        pollMillis = poll;
        Thread.ofVirtual().start(() -> relay("relay-1"));
        Thread.ofVirtual().start(OutboxDemo::consumer);
        Thread.sleep(5000);                                  // let the consumer join its group
        try (Connection db = connect()) {
            for (long id = 1; id <= 300; id++) { placeOrder(db, id, 1, 100); Thread.sleep(37); }
            Thread.sleep(3000);
            running.set(false);
            try (var rs = db.createStatement().executeQuery("""
                    SELECT percentile_cont(ARRAY[0.5, 0.99]) WITHIN GROUP (ORDER BY ms), max(ms)
                      FROM (SELECT extract(epoch FROM p.processed_at - o.created_at) * 1000 AS ms
                              FROM outbox o JOIN processed_events p ON p.event_id = o.id) t""")) {
                rs.next();
                Double[] pct = (Double[]) rs.getArray(1).getArray();
                System.out.printf("poll every %d ms: p50 %.0f ms, p99 %.0f ms, max %.0f ms%n",
                        poll, pct[0], pct[1], rs.getDouble(2));
            }
        }
    }

    public static void main(String[] args) throws Exception {
        buggyCommit = args.length > 0 && args[0].equals("buggy");
        try (var admin = Admin.create(Map.<String, Object>of("bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092")))) {
            admin.createTopics(List.of(new NewTopic(TOPIC, 3, (short) 1))).all().get();
        }
        try (Connection db = connect()) {
            db.createStatement().execute("""
                    DROP TABLE IF EXISTS orders, outbox, processed_events, customer_totals;
                    CREATE TABLE orders (id bigint PRIMARY KEY, customer_id bigint NOT NULL,
                                         total_cents bigint NOT NULL, created_at timestamptz DEFAULT now());
                    CREATE TABLE outbox (id bigserial PRIMARY KEY, aggregate_id bigint NOT NULL,
                                         event_type text NOT NULL, payload jsonb NOT NULL,
                                         created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                                         published_at timestamptz);
                    CREATE INDEX outbox_unpublished ON outbox (id) WHERE published_at IS NULL;
                    CREATE TABLE processed_events (event_id bigint PRIMARY KEY,
                                                   processed_at timestamptz DEFAULT clock_timestamp());
                    CREATE TABLE customer_totals (customer_id bigint PRIMARY KEY, total_cents bigint NOT NULL);
                    """);
        }
        if (args.length > 0 && args[0].equals("latency")) { latency(Long.parseLong(args[1])); return; }
        failRate.put("relay.afterPublish", 0.20);
        failRate.put("relay.beforePublish", 0.02);
        failRate.put("consumer.beforeDbCommit", 0.03);
        failRate.put("consumer.afterDbCommit", 0.03);

        long start = System.nanoTime();
        Thread.ofVirtual().start(() -> relay("relay-1"));
        Thread.ofVirtual().start(() -> relay("relay-2"));
        Thread.ofVirtual().start(OutboxDemo::consumer);

        var random = new Random(42);
        try (Connection db = connect()) {
            for (long id = 1; id <= 1000; id++) placeOrder(db, id, 1 + random.nextInt(50), 1 + random.nextInt(200));
            for (int i = 0; i < 600 && single(db, "SELECT count(*) FROM processed_events") < 1000; i++) Thread.sleep(100);
            running.set(false);
            Thread.sleep(1500);

            System.out.println("crashes injected: " + crashes);
            System.out.printf("delivered %d, applied %d, skipped as duplicates %d%n",
                    delivered.get(), applied.get(), skipped.get());
            long orders = single(db, "SELECT sum(total_cents) FROM orders");
            long totals = single(db, "SELECT coalesce(sum(total_cents), 0) FROM customer_totals");
            System.out.printf("sum(orders) = %d, sum(customer_totals) = %d, match = %b%n", orders, totals, orders == totals);
            System.out.printf("processed_events: %d rows; unpublished outbox rows: %d; took %.1f s%n",
                    single(db, "SELECT count(*) FROM processed_events"),
                    single(db, "SELECT count(*) FROM outbox WHERE published_at IS NULL"),
                    (System.nanoTime() - start) / 1e9);
        }
    }
}
```

```bash
java -cp "lib/*" -Dorg.slf4j.simpleLogger.defaultLogLevel=warn OutboxDemo.java
```

```
crashes injected: {consumer.afterDbCommit=40, consumer.beforeDbCommit=44, relay.afterPublish=54, relay.beforePublish=16}
delivered 1264, applied 1000, skipped as duplicates 220
sum(orders) = 99491, sum(customer_totals) = 99491, match = true
processed_events: 1000 rows; unpublished outbox rows: 0; took 41.5 s
```

Some notes on the design of the harness itself:

- Each worker owns its connection and client inside `try`-with-resources, so a `Crash` closes them without a commit, as a dead process would. The outer `while` loop is the process supervisor restarting it.
- The producer has `enable.idempotence=false` on purpose. With it on, some retry duplicates would be removed by the broker, and we want every duplicate in this test to come from our crash windows, so the consumer's deduplication is what's being tested.
- The consumer uses `group.protocol=consumer`, so a crashed consumer's partitions go back to the group quickly when it closes. A real crash, where the process just vanishes, costs you the session timeout (45 seconds by default) before the partitions move.
- The program also has a `latency` mode (`java ... OutboxDemo.java latency 200`) that turns failpoints off and prints the end-to-end percentiles shown in the article.
