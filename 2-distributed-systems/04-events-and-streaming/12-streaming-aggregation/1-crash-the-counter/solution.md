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
import java.util.*;

public class WindowCounter {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/events");
    static final String TOPIC = "clicks-by-time-" + System.currentTimeMillis();
    static final double ALLOWED_LATENESS = 30;   // seconds
    static int handled = 0;

    static Connection connect() throws Exception {
        return DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"));
    }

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

    public static void main(String[] args) throws Exception {
        try (var admin = Admin.create(Map.<String, Object>of("bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092")))) {
            admin.createTopics(List.of(new NewTopic(TOPIC, 1, (short) 1))).all().get();
        }
        // The stream from the previous article, written in arrival order.
        var random = new Random(8);
        record Event(double eventTime, double arrivalTime) {}
        var events = new ArrayList<Event>();
        int[] truth = new int[20];
        for (int i = 0; i < 20_000; i++) {
            double et = random.nextDouble() * 600;
            double r = random.nextDouble();
            double delay = r < 0.90 ? -2 * Math.log(1 - random.nextDouble())
                         : r < 0.98 ? 20 + random.nextDouble() * 70
                         : 90 + random.nextDouble() * 210;
            events.add(new Event(et, et + delay));
            truth[(int) (et / 60)]++;
        }
        events.sort(Comparator.comparingDouble(Event::arrivalTime));
        try (var producer = new KafkaProducer<String, String>(Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "key.serializer", StringSerializer.class,
                "value.serializer", StringSerializer.class))) {
            for (var e : events) producer.send(new ProducerRecord<>(TOPIC, String.valueOf(e.eventTime())));
        }
        try (Connection db = connect()) {
            db.createStatement().execute("""
                    DROP TABLE IF EXISTS win_counts, win_state;
                    CREATE TABLE win_counts (window_start int PRIMARY KEY, n int NOT NULL);
                    CREATE TABLE win_state (id int PRIMARY KEY, next_offset bigint NOT NULL,
                                            watermark double precision NOT NULL, late int NOT NULL);
                    INSERT INTO win_state VALUES (1, 0, '-Infinity', 0);""");
        }

        try { run(7_250); } catch (IllegalStateException crash) {
            System.out.println("crashed after handling " + handled + " events");
        }
        run(-1);
        System.out.println("handled " + handled + " events in total; 20,000 were produced");

        try (Connection db = connect()) {
            var rs = db.createStatement().executeQuery("SELECT window_start, n FROM win_counts ORDER BY 1 LIMIT 4");
            System.out.println("minute | true | counted | difference");
            while (rs.next()) {
                int m = rs.getInt(1) / 60;
                System.out.printf("%6d | %4d | %7d | %+d%n", m, truth[m], rs.getInt(2), rs.getInt(2) - truth[m]);
            }
            rs = db.createStatement().executeQuery(
                    "SELECT (SELECT sum(n) FROM win_counts), late FROM win_state");
            rs.next();
            System.out.printf("counted %d + late %d = %d%n", rs.getInt(1), rs.getInt(2), rs.getInt(1) + rs.getInt(2));
        }
    }
}
```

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

For several crashes, call `run` in a loop with a growing crash point, for example `for (int c = 3_000; c < 20_000; c += 3_700) try { run(c); } catch (IllegalStateException e) { }`, then `run(-1)`. The counts stay identical, because every batch is applied exactly once whatever happens to the process: the only thing crashes change is how many events are handled (and thrown away) more than once.
