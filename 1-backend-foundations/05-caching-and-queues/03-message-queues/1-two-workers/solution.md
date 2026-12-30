```java
import redis.clients.jedis.Jedis;
import redis.clients.jedis.StreamEntryID;
import redis.clients.jedis.params.XReadGroupParams;
import java.util.Map;

public class TwoWorkers {
    public static void main(String[] args) throws Exception {
        try (var redis = new Jedis("localhost", 6379)) {
            redis.del("jobs");
            redis.xgroupCreate("jobs", "mailers", new StreamEntryID(), true);
            for (int i = 0; i < 10; i++) redis.xadd("jobs", StreamEntryID.NEW_ENTRY, Map.of("job", "email-" + i));
        }
        Thread a = Thread.ofVirtual().start(() -> work("worker-a", 100));
        Thread b = Thread.ofVirtual().start(() -> work("worker-b", 300));   // three times slower
        a.join();
        b.join();
    }

    static void work(String name, long millisPerJob) {
        try (var redis = new Jedis("localhost", 6379)) {           // one connection per worker
            while (true) {
                var got = redis.xreadGroup("mailers", name, new XReadGroupParams().count(1).block(500),
                        Map.of("jobs", StreamEntryID.XREADGROUP_UNDELIVERED_ENTRY));
                if (got == null) return;                           // nothing new for 500 ms: stop
                for (var e : got.getFirst().getValue()) {
                    Thread.sleep(millisPerJob);                    // "send the email"
                    redis.xack("jobs", "mailers", e.getID());
                    System.out.println(name + " sent " + e.getFields().get("job"));
                }
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}
```

A typical run:

```
worker-a sent email-1
worker-a sent email-2
worker-b sent email-0
worker-a sent email-3
worker-a sent email-5
worker-a sent email-6
worker-b sent email-4
worker-a sent email-7
worker-a sent email-9
worker-b sent email-8
```

Two things to notice:

- **The split follows speed, not fairness.** Each worker asks for the next message when it's free, so the fast worker did 7 jobs and the slow one 3. That's what you want: work flows to whoever has capacity. With `COUNT 10`, the first worker to ask would have grabbed everything and the other would have sat idle.
- **Order is lost.** `email-0` went out third, and `email-4` after `email-6`. Within the stream the messages are ordered; once two workers process them in parallel, they finish in whatever order the workers finish. If order matters for some messages, they must go through one sequential consumer.
