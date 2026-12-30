```java
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewPartitions;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.serialization.StringSerializer;
import java.util.List;
import java.util.Map;

public class AddPartitions {
    public static void main(String[] args) throws Exception {
        String topic = "accounts-" + System.currentTimeMillis();
        try (var admin = Admin.create(Map.<String, Object>of("bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092")));
             var producer = new KafkaProducer<String, String>(Map.of(
                     "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                     "key.serializer", StringSerializer.class,
                     "value.serializer", StringSerializer.class,
                     "metadata.max.age.ms", 1000))) {   // refresh topic metadata every second
            admin.createTopics(List.of(new NewTopic(topic, 6, (short) 1))).all().get();

            var before = producer.send(new ProducerRecord<>(topic, "user0", "deposit 100")).get();
            System.out.println("before: user0 -> partition " + before.partition());

            admin.createPartitions(Map.of(topic, NewPartitions.increaseTo(12))).all().get();
            Thread.sleep(2000);   // give the producer time to see 12 partitions

            var after = producer.send(new ProducerRecord<>(topic, "user0", "withdraw 30")).get();
            System.out.println("after:  user0 -> partition " + after.partition());
        }
    }
}
```

```
before: user0 -> partition 3
after:  user0 -> partition 9
```

The partition is `murmur2("user0") mod N`, and N changed from 6 to 12, exactly as `WhichPartition` predicted. The deposit is in partition 3 and the withdrawal in partition 9. Different consumers may own those partitions, and nothing orders them relative to each other: the withdrawal can be processed before the deposit. For a balance that must never go negative, that's a real bug.

Without the low `metadata.max.age.ms` (5 minutes by default), the producer keeps using its cached view of 6 partitions for a while, so the key moves later, at a moment you don't control.
