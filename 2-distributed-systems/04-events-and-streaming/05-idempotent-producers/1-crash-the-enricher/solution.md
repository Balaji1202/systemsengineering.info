```java
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.consumer.OffsetAndMetadata;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import java.time.Duration;
import java.util.*;

public class Enricher {
    static final String IN = "orders-in-" + System.currentTimeMillis(), OUT = IN.replace("in", "out");
    static int written = 0;

    static KafkaConsumer<String, String> consumer(String group, String isolation) {
        return new KafkaConsumer<>(Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "group.id", group,
                "auto.offset.reset", "earliest",
                "enable.auto.commit", false,
                "isolation.level", isolation,
                "max.poll.records", 100,
                "key.deserializer", StringDeserializer.class,
                "value.deserializer", StringDeserializer.class));
    }

    static KafkaProducer<String, String> producer(String transactionalId) {
        var config = new HashMap<String, Object>(Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "key.serializer", StringSerializer.class,
                "value.serializer", StringSerializer.class));
        if (transactionalId != null) config.put("transactional.id", transactionalId);
        return new KafkaProducer<>(config);
    }

    // Read IN, write an enriched record to OUT for each input. Throws to simulate a crash.
    static void run(boolean transactional, int crashAfter) {
        String group = "enricher-" + transactional;
        try (var in = consumer(group, "read_committed");
             var out = producer(transactional ? "enricher-0" : null)) {
            if (transactional) out.initTransactions();     // also fences any older instance with this id
            in.subscribe(List.of(IN));
            int emptyPolls = 0;
            while (emptyPolls < 3) {
                var batch = in.poll(Duration.ofSeconds(1));
                if (batch.isEmpty()) { emptyPolls++; continue; }
                if (transactional) out.beginTransaction();
                var offsets = new HashMap<TopicPartition, OffsetAndMetadata>();
                for (var r : batch) {
                    if (written == crashAfter) throw new IllegalStateException("crash");
                    out.send(new ProducerRecord<>(OUT, r.key(), r.value() + " enriched"));
                    written++;
                    offsets.put(new TopicPartition(r.topic(), r.partition()), new OffsetAndMetadata(r.offset() + 1));
                }
                if (transactional) {
                    out.sendOffsetsToTransaction(offsets, in.groupMetadata());   // input offsets join the transaction
                    out.commitTransaction();                                     // outputs + offsets, or neither
                } else {
                    out.flush();
                    in.commitSync(offsets);                                      // at-least-once
                }
            }
        }
    }

    static void experiment(boolean transactional) {
        written = 0;
        try { run(transactional, 450); } catch (IllegalStateException crash) { }
        run(transactional, -1);
        // Count what a read_committed reader of OUT sees.
        var seen = new ArrayList<String>();
        try (var reader = consumer("audit-" + transactional + System.nanoTime(), "read_committed")) {
            reader.subscribe(List.of(OUT));
            for (int empty = 0; empty < 3; ) {
                var batch = reader.poll(Duration.ofSeconds(1));
                if (batch.isEmpty()) empty++;
                batch.forEach(r -> seen.add(r.value()));
            }
        }
        long distinct = seen.stream().distinct().count();
        System.out.printf("%-14s records written %4d, visible %4d, distinct %4d%n",
                transactional ? "transactional:" : "plain:", written, seen.size(), distinct);
    }

    public static void main(String[] args) throws Exception {
        try (var admin = Admin.create(Map.<String, Object>of("bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092")))) {
            admin.createTopics(List.of(new NewTopic(IN, 1, (short) 1), new NewTopic(OUT, 1, (short) 1))).all().get();
        }
        try (var p = producer(null)) {
            for (int i = 0; i < 1000; i++) p.send(new ProducerRecord<>(IN, "order-" + i, "order-" + i));
        }
        experiment(false);
        // a fresh output topic for the transactional run
        try (var admin = Admin.create(Map.<String, Object>of("bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092")))) {
            admin.deleteTopics(List.of(OUT)).all().get();
            Thread.sleep(2000);
            admin.createTopics(List.of(new NewTopic(OUT, 1, (short) 1))).all().get();
        }
        experiment(true);
    }
}
```

```
plain:         records written 1050, visible 1050, distinct 1000
transactional: records written 1050, visible 1000, distinct 1000
```

The crash is a thrown exception inside `try`-with-resources. In the plain run, closing the producer flushes the records it had already accepted, so the 50 outputs of the half-done batch reach the topic, and the input offsets for that batch were never committed: after the restart they're processed again, and 50 outputs appear twice.

In the transactional run, closing the producer leaves its transaction open and uncommitted. The restarted run calls `initTransactions()` with the same `transactional.id`, `enricher-0`, which makes the broker abort that transaction. Its 50 records stay in the log, but a `read_committed` reader skips them: 1,000 visible, all distinct.

Change the auditor to `read_uncommitted` and the transactional run shows 1,050 again. Exactly-once is a contract between transactional producers and `read_committed` consumers; a consumer that doesn't opt in gets nothing from it.
