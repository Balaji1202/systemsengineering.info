The complete dead-letter example from the article, for reference:

```java
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.consumer.OffsetAndMetadata;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.Map;

public class DeadLetters {
    static final String TOPIC = "invoice-requests-" + System.currentTimeMillis(), DLQ = TOPIC + ".dlq";
    static final int MAX_ATTEMPTS = 3;

    static void process(ConsumerRecord<String, String> r) {
        long cents = Long.parseLong(r.value());              // a malformed value throws
        System.out.println("invoiced order " + r.key() + ": " + cents + " cents");
    }

    public static void main(String[] args) throws Exception {
        try (var admin = Admin.create(Map.<String, Object>of("bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092")))) {
            admin.createTopics(List.of(new NewTopic(TOPIC, 1, (short) 1), new NewTopic(DLQ, 1, (short) 1))).all().get();
        }
        var producer = new KafkaProducer<String, String>(Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "key.serializer", StringSerializer.class,
                "value.serializer", StringSerializer.class));
        producer.send(new ProducerRecord<>(TOPIC, "4821", "12900"));
        producer.send(new ProducerRecord<>(TOPIC, "4822", "12,900"));     // the poison message
        producer.send(new ProducerRecord<>(TOPIC, "4823", "4500"));
        producer.flush();

        try (var consumer = new KafkaConsumer<String, String>(Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "group.id", "invoicing",
                "auto.offset.reset", "earliest",
                "enable.auto.commit", false,
                "key.deserializer", StringDeserializer.class,
                "value.deserializer", StringDeserializer.class))) {
            consumer.subscribe(List.of(TOPIC));
            for (int empty = 0; empty < 3; ) {
                var batch = consumer.poll(Duration.ofSeconds(1));
                if (batch.isEmpty()) empty++;
                for (var r : batch) {
                    for (int attempt = 1; ; attempt++) {
                        try {
                            process(r);
                            break;
                        } catch (Exception e) {
                            if (attempt < MAX_ATTEMPTS) continue;          // real code backs off here
                            var dead = new ProducerRecord<>(DLQ, r.key(), r.value());
                            dead.headers().add("error", e.toString().getBytes(StandardCharsets.UTF_8));
                            dead.headers().add("source", (r.topic() + "/" + r.partition() + "/" + r.offset())
                                    .getBytes(StandardCharsets.UTF_8));
                            producer.send(dead).get();                    // parked, durably
                            System.out.println("dead-lettered order " + r.key() + ": " + e.getMessage());
                            break;
                        }
                    }
                    consumer.commitSync(Map.of(new TopicPartition(r.topic(), r.partition()),
                            new OffsetAndMetadata(r.offset() + 1)));       // move past it either way
                }
            }
        }
        producer.close();
    }
}
```

The replay tool:

```java
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.consumer.OffsetAndMetadata;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.function.UnaryOperator;

public class ReplayDeadLetters {
    public static void main(String[] args) throws Exception {
        String dlq = args[0], target = args[1];
        // The fix for this incident: amounts were sent with a thousands separator.
        UnaryOperator<String> repair = value -> value.replace(",", "");

        try (var consumer = new KafkaConsumer<String, String>(Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "group.id", "dlq-replayer",
                "auto.offset.reset", "earliest",
                "enable.auto.commit", false,
                "key.deserializer", StringDeserializer.class,
                "value.deserializer", StringDeserializer.class));
             var producer = new KafkaProducer<String, String>(Map.of(
                     "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                     "key.serializer", StringSerializer.class,
                     "value.serializer", StringSerializer.class))) {
            consumer.subscribe(List.of(dlq));
            for (int empty = 0; empty < 3; ) {
                var batch = consumer.poll(Duration.ofSeconds(1));
                if (batch.isEmpty()) { empty++; continue; }
                for (var r : batch) {
                    var source = new String(r.headers().lastHeader("source").value(), StandardCharsets.UTF_8);
                    var fixed = repair.apply(r.value());
                    var out = new ProducerRecord<>(target, r.key(), fixed);
                    out.headers().add("replayed-from", source.getBytes(StandardCharsets.UTF_8));
                    producer.send(out).get();                         // same key: same partition as before
                    System.out.printf("replayed order %s from %s: %s -> %s%n", r.key(), source, r.value(), fixed);
                    consumer.commitSync(Map.of(new TopicPartition(r.topic(), r.partition()),
                            new OffsetAndMetadata(r.offset() + 1)));
                }
            }
        }
    }
}
```

```bash
java -cp "lib/*" -Dorg.slf4j.simpleLogger.defaultLogLevel=warn ReplayDeadLetters.java \
  invoice-requests-1798604740634.dlq invoice-requests-1798604740634
```

```
replayed order 4822 from invoice-requests-1798604740634/0/1: 12,900 -> 12900
```

The invoicing group had committed offset 3 (past all three original records), so a consumer resuming in that group reads only the replayed record at offset 3:

```bash
docker exec se-kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 \
  --topic invoice-requests-1798604740634 --group invoicing --formatter-property print.key=true --timeout-ms 4000
```

```
4822	12900
```

After four seconds with nothing new, `--timeout-ms` stops the console consumer, which prints an `ERROR ... TimeoutException` line on its way out. That's how the option ends it, not a problem.

**Same key**, so the replayed record lands in the same partition as the rest of order 4822's events, and a consumer that keeps per-order state sees them in one place.

**Ordering can still break.** The replayed event is now *after* everything published for order 4822 since the failure. If an `OrderCancelled` for 4822 arrived meanwhile, the consumer sees the cancellation first and the original request second. Consumers of ordered streams must either check a version or sequence number on each event and ignore stale ones, or, when a record is dead-lettered, park every later record for the same key as well until it's resolved.

The replay tool itself commits each dead letter only after the republish is acknowledged, so a crash can duplicate a replay but not lose one, and the invoicing consumer's dedup absorbs duplicates.
