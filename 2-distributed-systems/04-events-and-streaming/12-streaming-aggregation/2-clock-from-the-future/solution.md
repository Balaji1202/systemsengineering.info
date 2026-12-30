The guard needs a trustworthy "now" for each record. The event time comes from the device; the **record timestamp** is set when the record is produced, close to its arrival. The program writes each record with an explicit timestamp (`BASE` plus its simulated arrival time) and rejects events that claim to be more than 60 seconds ahead of it:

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

public class GuardedCounter {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/events");
    static final String TOPIC = "clicks-by-time-" + System.currentTimeMillis();
    static final double ALLOWED_LATENESS = 30;   // seconds
    static int handled = 0;
    static final long BASE = 1_798_600_000_000L;        // the stream's "wall clock" start, in ms
    static final double MAX_AHEAD = 60;                 // seconds an event may claim to be ahead of its arrival
    static boolean guard = true;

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
                    "UPDATE win_state SET next_offset = ?, watermark = ?, late = late + ?, rejected = rejected + ? WHERE id = 1");

            int emptyPolls = 0;
            while (emptyPolls < 3) {
                var batch = consumer.poll(Duration.ofSeconds(1));
                if (batch.isEmpty()) { emptyPolls++; continue; }

                // 2. Count the batch in memory.
                var counts = new TreeMap<Integer, Integer>();
                int late = 0, rejected = 0;
                for (var r : batch) {
                    if (handled == crashAfter) throw new IllegalStateException("crash");
                    handled++;
                    nextOffset = r.offset() + 1;
                    double eventTime = Double.parseDouble(r.value());
                    double arrival = (r.timestamp() - BASE) / 1000.0;      // when the record reached Kafka
                    if (guard && eventTime > arrival + MAX_AHEAD) {        // claims to come from the future
                        rejected++;
                        continue;
                    }
                    watermark = Math.max(watermark, eventTime - ALLOWED_LATENESS);
                    int window = (int) (eventTime / 60) * 60;
                    if (window + 60 <= watermark) late++;               // its window has closed
                    else counts.merge(window, 1, Integer::sum);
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
                saveState.setInt(4, rejected);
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
            for (int i = 0; i < events.size(); i++) {
                var e = events.get(i);
                long ts = BASE + (long) (e.arrivalTime() * 1000);
                producer.send(new ProducerRecord<>(TOPIC, null, ts, null, String.valueOf(e.eventTime())));
                if (i == 5_000) {                                 // a device whose clock is a year ahead
                    producer.send(new ProducerRecord<>(TOPIC, null, ts, null, String.valueOf(e.eventTime() + 365 * 86_400)));
                }
            }
        }
        try (Connection db = connect()) {
            db.createStatement().execute("""
                    DROP TABLE IF EXISTS win_counts, win_state;
                    CREATE TABLE win_counts (window_start int PRIMARY KEY, n int NOT NULL);
                    CREATE TABLE win_state (id int PRIMARY KEY, next_offset bigint NOT NULL,
                                            watermark double precision NOT NULL, late int NOT NULL,
                                            rejected int NOT NULL);
                    INSERT INTO win_state VALUES (1, 0, '-Infinity', 0, 0);""");
        }

        guard = args.length == 0 || !args[0].equals("noguard");
        run(-1);
        System.out.println("guard " + (guard ? "on" : "off") + ", handled " + handled + " events (20,000 real + 1 bad)");

        try (Connection db = connect()) {
            var rs = db.createStatement().executeQuery("SELECT window_start, n FROM win_counts WHERE window_start < 600 ORDER BY 1 LIMIT 4");
            System.out.println("minute | true | counted | difference");
            while (rs.next()) {
                int m = rs.getInt(1) / 60;
                System.out.printf("%6d | %4d | %7d | %+d%n", m, truth[m], rs.getInt(2), rs.getInt(2) - truth[m]);
            }
            rs = db.createStatement().executeQuery(
                    "SELECT (SELECT sum(n) FROM win_counts WHERE window_start < 600), late, rejected FROM win_state");
            rs.next();
            System.out.printf("counted %d, late %d, rejected %d%n", rs.getInt(1), rs.getInt(2), rs.getInt(3));
        }
    }
}
```

```
guard off, handled 20001 events (20,000 real + 1 bad)
minute | true | counted | difference
     0 | 2053 |    1957 | -96
     1 | 1969 |    1848 | -121
     2 | 2020 |    1108 | -912
counted 4913, late 15087, rejected 0
```

```
guard on, handled 20001 events (20,000 real + 1 bad)
minute | true | counted | difference
     0 | 2053 |    1957 | -96
     1 | 1969 |    1848 | -121
     2 | 2020 |    1917 | -103
     3 | 2077 |    1973 | -104
counted 19063, late 937, rejected 1
```

Without the guard, one bad event moved the watermark a year ahead. Every window closed at once, and every one of the 15,000 events after it was dropped as late: minute 2 was cut off mid-way, and minutes 3 to 9 don't exist. With the guard, the bad event is rejected and counted, and the results are identical to a clean run.

Note that `nextOffset` moves for rejected records too; otherwise a rejected record at the end of a batch would be read again after a restart. In production, send rejected events to a side topic with the reason, so the device's clock problem can be investigated.
