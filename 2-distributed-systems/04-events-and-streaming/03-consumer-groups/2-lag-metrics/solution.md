```java
import com.sun.net.httpserver.HttpServer;
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.OffsetSpec;
import org.apache.kafka.common.TopicPartition;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;

public class LagExporter {
    public static void main(String[] args) throws Exception {
        String group = args[0];
        var admin = Admin.create(Map.<String, Object>of("bootstrap.servers", System.getenv().getOrDefault("BOOTSTRAP_SERVERS", "localhost:9092")));

        int port = Integer.parseInt(System.getenv().getOrDefault("PORT", "9400"));
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", port), 0);
        server.createContext("/metrics", exchange -> {
            var body = new StringBuilder("# TYPE kafka_consumer_lag gauge\n");
            try {
                var committed = admin.listConsumerGroupOffsets(group).partitionsToOffsetAndMetadata().get();
                Map<TopicPartition, OffsetSpec> request = new HashMap<>();
                committed.keySet().forEach(tp -> request.put(tp, OffsetSpec.latest()));
                var ends = admin.listOffsets(request).all().get();
                committed.forEach((tp, offset) -> body.append(String.format(
                        "kafka_consumer_lag{group=\"%s\",topic=\"%s\",partition=\"%d\"} %d%n",
                        group, tp.topic(), tp.partition(), ends.get(tp).offset() - offset.offset())));
            } catch (Exception e) {
                exchange.sendResponseHeaders(500, -1);
                return;
            }
            byte[] bytes = body.toString().getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "text/plain; version=0.0.4");
            exchange.sendResponseHeaders(200, bytes.length);
            try (var out = exchange.getResponseBody()) { out.write(bytes); }
        });
        server.start();
        System.out.println("serving http://127.0.0.1:" + port + "/metrics");
    }
}
```

```bash
java -cp "lib/*" -Dorg.slf4j.simpleLogger.defaultLogLevel=warn LagExporter.java click-counter
curl -s 127.0.0.1:9400/metrics
```

```
# TYPE kafka_consumer_lag gauge
kafka_consumer_lag{group="click-counter",topic="clicks-1798604053736",partition="0"} 289
kafka_consumer_lag{group="click-counter",topic="clicks-1798604053736",partition="1"} 279
kafka_consumer_lag{group="click-counter",topic="clicks-1798604053736",partition="2"} 864
```

Computing lag outside the consumer has an advantage: it still works when the consumer is dead, which is exactly when you need it. (In production, an exporter such as the Kafka exporter for Prometheus does this for every group.)

Alert rules:

- **Growing backlog**: lag on a partition rose over the last 10 minutes and is above a small floor.

  ```text
  delta(kafka_consumer_lag[10m]) > 0 and kafka_consumer_lag > 1000
  ```

- **Stuck partition**: lag is above zero and the group's committed offset hasn't moved for 5 minutes. The lag gauge alone can't tell "stuck" from "busy but keeping pace", so also export the committed offset (one more line per partition, from the same `committed` map):

  ```text
  changes(kafka_consumer_committed_offset[5m]) == 0 and kafka_consumer_lag > 0
  ```

Message lag doesn't tell you **time** lag. For that, the consumer itself should export the age of the record it's processing (now minus the record's timestamp), and you alert when it stays above your target, for example 60 seconds for 5 minutes.
