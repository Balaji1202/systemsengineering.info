```java
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import java.sql.Connection;
import java.sql.DriverManager;
import java.time.Duration;
import java.util.List;
import java.util.Map;

public class DedupConsumer {
    static final String TOPIC = "payments-" + System.currentTimeMillis();
    static int handled = 0;

    static void run(Connection db, int crashAfter) throws Exception {
        try (var consumer = new KafkaConsumer<String, String>(Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "group.id", "ledger",
                "auto.offset.reset", "earliest",
                "enable.auto.commit", false,
                "max.poll.records", 100,
                "key.deserializer", StringDeserializer.class,
                "value.deserializer", StringDeserializer.class))) {
            consumer.subscribe(List.of(TOPIC));
            var insert = db.prepareStatement(
                    "INSERT INTO credited (payment_id) VALUES (?) ON CONFLICT DO NOTHING");
            int emptyPolls = 0;
            while (emptyPolls < 3) {
                var batch = consumer.poll(Duration.ofSeconds(1));
                if (batch.isEmpty()) { emptyPolls++; continue; }
                for (var r : batch) {
                    if (handled == crashAfter) throw new IllegalStateException("crash");
                    insert.setInt(1, Integer.parseInt(r.value()));
                    insert.executeUpdate();                       // a repeat inserts nothing
                    handled++;
                }
                consumer.commitSync();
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
        String url = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/events");
        try (Connection db = DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD"))) {
            db.createStatement().execute("DROP TABLE IF EXISTS credited");
            db.createStatement().execute("CREATE TABLE credited (payment_id int PRIMARY KEY)");
            try { run(db, 450); } catch (IllegalStateException crash) { }
            run(db, -1);
            var rs = db.createStatement().executeQuery("SELECT count(*) FROM credited");
            rs.next();
            System.out.println("messages handled: " + handled + ", rows in credited: " + rs.getInt(1));
        }
    }
}
```

The classpath now also needs the Postgres JDBC driver (`org.postgresql:postgresql:42.7.15`).

```
messages handled: 1050, rows in credited: 1000
```

Fifty records were delivered twice, exactly as before, but the second insert of each did nothing. The duplicates still happen; they just no longer matter.

Here the effect *is* the marker, so one statement is enough. When the effect is something else (adding to a balance), insert the event id into a `processed_events` table and apply the effect in the **same transaction**, as the article shows.
