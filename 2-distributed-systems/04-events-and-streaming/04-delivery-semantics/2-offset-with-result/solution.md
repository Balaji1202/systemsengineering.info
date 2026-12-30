```java
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import java.sql.Connection;
import java.sql.DriverManager;
import java.time.Duration;
import java.util.List;
import java.util.Map;

public class OffsetInDb {
    static final String TOPIC = "payments-" + System.currentTimeMillis();
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/events");
    static int handled = 0;

    static void run(int crashAfter) throws Exception {
        try (Connection db = DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"));
             var consumer = new KafkaConsumer<String, String>(Map.of(
                     "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                     "enable.auto.commit", false,
                     "max.poll.records", 100,
                     "key.deserializer", StringDeserializer.class,
                     "value.deserializer", StringDeserializer.class))) {
            db.setAutoCommit(false);
            var tp = new TopicPartition(TOPIC, 0);
            consumer.assign(List.of(tp));

            // Resume from the offset stored next to the results, not from Kafka.
            var q = db.prepareStatement("SELECT next_offset FROM consumer_position WHERE topic = ?");
            q.setString(1, TOPIC);
            var rs = q.executeQuery();
            consumer.seek(tp, rs.next() ? rs.getLong(1) : 0);
            db.commit();

            var credit = db.prepareStatement("INSERT INTO credits (payment_id) VALUES (?)");
            var save = db.prepareStatement("""
                    INSERT INTO consumer_position (topic, next_offset) VALUES (?, ?)
                    ON CONFLICT (topic) DO UPDATE SET next_offset = EXCLUDED.next_offset""");
            int emptyPolls = 0;
            while (emptyPolls < 3) {
                var batch = consumer.poll(Duration.ofSeconds(1));
                if (batch.isEmpty()) { emptyPolls++; continue; }
                long next = 0;
                for (var r : batch) {
                    if (handled == crashAfter) throw new IllegalStateException("crash");  // rolls back the batch
                    credit.setInt(1, Integer.parseInt(r.value()));
                    credit.executeUpdate();
                    handled++;
                    next = r.offset() + 1;
                }
                save.setString(1, TOPIC);
                save.setLong(2, next);
                save.executeUpdate();
                db.commit();                         // the effects and the position, atomically
            }
        }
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
        try (Connection db = DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"))) {
            db.createStatement().execute("DROP TABLE IF EXISTS credits, consumer_position");
            db.createStatement().execute("CREATE TABLE credits (payment_id int NOT NULL)");   // no unique key on purpose
            db.createStatement().execute("CREATE TABLE consumer_position (topic text PRIMARY KEY, next_offset bigint NOT NULL)");
        }
        try { run(450); } catch (IllegalStateException crash) { }
        run(-1);
        try (Connection db = DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"))) {
            var rs = db.createStatement().executeQuery("SELECT count(*), count(DISTINCT payment_id) FROM credits");
            rs.next();
            System.out.printf("handled %d, rows %d, distinct %d%n", handled, rs.getInt(1), rs.getInt(2));
        }
    }
}
```

```
handled 1050, rows 1000, distinct 1000
```

The crash happened halfway through the batch 400 to 499. The 50 inserts for 400 to 449 were inside an uncommitted transaction; when the connection closed, Postgres rolled them back, together with the position update. The restart read `next_offset = 400` and redid the batch. Fifty records were handled twice, yet each row exists once, without any unique constraint.

The cost: the consumer manages its own position, so Kafka's tools (`kafka-consumer-groups.sh`, lag exporters) no longer see it. With `subscribe` and several partitions, you'd do the `seek` in `onPartitionsAssigned` for each partition you're given. [Restart-safe streaming aggregation](info:streaming-aggregation) uses the same technique for window counts.
