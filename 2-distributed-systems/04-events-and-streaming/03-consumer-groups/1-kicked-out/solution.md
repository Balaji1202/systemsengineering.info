```java
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.ConsumerRebalanceListener;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import java.time.Duration;
import java.util.Collection;
import java.util.List;
import java.util.Map;

public class SlowConsumer {
    static final String TOPIC = "reports-" + System.currentTimeMillis();
    static final long START = System.currentTimeMillis();
    static String t() { return String.format("%5.1fs  ", (System.currentTimeMillis() - START) / 1000.0); }

    static void consumer(String name, long workMillis) {
        try (var consumer = new KafkaConsumer<String, String>(Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "group.id", "report-builders",
                "group.protocol", "consumer",
                "auto.offset.reset", "earliest",
                "enable.auto.commit", false,
                "max.poll.interval.ms", 5000,           // must call poll() at least every 5 s
                "max.poll.records", 1,
                "key.deserializer", StringDeserializer.class,
                "value.deserializer", StringDeserializer.class))) {
            consumer.subscribe(List.of(TOPIC), new ConsumerRebalanceListener() {
                public void onPartitionsAssigned(Collection<TopicPartition> p) { System.out.println(t() + name + " assigned " + p); }
                public void onPartitionsRevoked(Collection<TopicPartition> p) { System.out.println(t() + name + " revoked " + p); }
                public void onPartitionsLost(Collection<TopicPartition> p) { System.out.println(t() + name + " LOST " + p); }
            });
            long end = System.currentTimeMillis() + 25_000;
            while (System.currentTimeMillis() < end) {
                for (var r : consumer.poll(Duration.ofMillis(200))) {
                    if (workMillis > 1000) System.out.println(t() + name + " working on " + r.key() + " from partition " + r.partition());
                    Thread.sleep(workMillis);
                }
                try {
                    consumer.commitSync();
                } catch (Exception e) {
                    System.out.println(t() + name + " commit failed: " + e.getClass().getSimpleName());
                }
            }
        } catch (InterruptedException e) { }
    }

    public static void main(String[] args) throws Exception {
        try (var admin = Admin.create(Map.<String, Object>of("bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092")))) {
            admin.createTopics(List.of(new NewTopic(TOPIC, 2, (short) 1))).all().get();
        }
        try (var producer = new KafkaProducer<String, String>(Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "key.serializer", StringSerializer.class,
                "value.serializer", StringSerializer.class))) {
            for (int i = 0; i < 1000; i++) producer.send(new ProducerRecord<>(TOPIC, "report-" + i, "build"));
        }
        var fast = Thread.ofVirtual().start(() -> consumer("fast", 50));
        Thread.sleep(3000);
        var slow = Thread.ofVirtual().start(() -> consumer("slow", 10_000));   // 10 s per record
        fast.join();
        slow.join();
    }
}
```

A typical run, with the client's own warnings shortened:

```
  0.4s  fast assigned [reports-1798605118344-0, reports-1798605118344-1]
  3.4s  slow assigned []
  5.5s  fast revoked [reports-1798605118344-1]
  8.4s  slow assigned [reports-1798605118344-1]
  8.5s  slow working on report-0 from partition 1
WARN ... Consumer poll timeout has expired. This means the time between subsequent calls to poll()
         was longer than the configured max.poll.interval.ms ...
ERROR ... OffsetCommit failed with UNKNOWN_MEMBER_ID
 18.6s  slow commit failed: CommitFailedException
 18.6s  slow LOST [reports-1798605118344-1]
 18.7s  slow assigned [reports-1798605118344-1]
 18.8s  slow working on report-0 from partition 1
```

Five seconds into the 10-second job, the client notices that `poll()` hasn't been called in time and leaves the group. When the work finishes, the commit is refused (`CommitFailedException`): the consumer is no longer a member, so it no longer owns the partition. The listener reports the partition as **lost**, not revoked: it was taken away without a chance to commit. The consumer rejoins, gets the partition back, and starts `report-0` **again**. With real work, this loops forever: every attempt takes too long, every commit fails, and the same record is processed over and over.

Fixes, in order of preference:

- Make the work per poll shorter: fewer records per poll (`max.poll.records`), or faster processing.
- If one record legitimately takes long (building a report), hand it to a job system (see [Job worker](info:job-worker)) and let the consumer only enqueue it, or raise `max.poll.interval.ms` above the worst-case processing time.
- Make the processing idempotent, because whatever you choose, a rebalance can always replay a record.
