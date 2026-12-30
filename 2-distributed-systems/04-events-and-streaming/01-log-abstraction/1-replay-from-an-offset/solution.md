```java
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.StringDeserializer;
import java.time.Duration;
import java.util.List;
import java.util.Map;

public class Replay {
    public static void main(String[] args) {
        int partition = Integer.parseInt(args[0]);
        long from = Long.parseLong(args[1]);
        int count = Integer.parseInt(args[2]);

        Map<String, Object> config = Map.of(
                "bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092"),
                "key.deserializer", StringDeserializer.class,
                "value.deserializer", StringDeserializer.class);

        try (var consumer = new KafkaConsumer<String, String>(config)) {
            var tp = new TopicPartition("orders", partition);
            consumer.assign(List.of(tp));        // no group: we pick the partition ourselves
            consumer.seek(tp, from);             // and the offset

            int printed = 0;
            while (printed < count) {
                for (var r : consumer.poll(Duration.ofSeconds(1))) {
                    if (printed == count) break;
                    System.out.printf("%d: %s%n", r.offset(), r.value());
                    printed++;
                }
            }
        }
    }
}
```

The second run prints exactly the same records. Reading a log doesn't remove anything: the consumer only moved its own position, in memory. And because this consumer has no `group.id`, it doesn't even save that position anywhere. [Consumer groups](info:consumer-groups) shows how a consumer remembers where it was.

`poll` may return more records than you asked for (up to `max.poll.records`, 500 by default), which is why the loop stops itself after `count`.
