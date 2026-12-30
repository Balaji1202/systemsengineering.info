A sorted set with the post id as both member and score gives idempotency for free: `ZADD` of an existing member just updates its score to the same value.

```java
import java.util.List;
import redis.clients.jedis.Jedis;
import redis.clients.jedis.Protocol;
import redis.clients.jedis.params.ZRangeParams;

public class FeedStore {
    static final int CAP = 800;
    private final Jedis redis;
    private final String prefix;

    FeedStore(Jedis redis, String prefix) {
        this.redis = redis;
        this.prefix = prefix;
    }

    // Idempotent: adding the same post id twice leaves one entry.
    void push(long userId, long postId) {
        String key = prefix + "feed:" + userId;
        redis.zadd(key, postId, Long.toString(postId));
        redis.zremrangeByRank(key, 0, -CAP - 1);       // keep the newest CAP ids
    }

    // Newest first, strictly older than the cursor (null = from the top).
    List<String> page(long userId, Long cursor, int limit) {
        String max = cursor == null ? "+inf" : "(" + cursor;
        var byScore = new ZRangeParams(Protocol.Keyword.BYSCORE, max, "-inf").rev().limit(0, limit);
        return redis.zrange(prefix + "feed:" + userId, byScore);
    }

    public static void main(String[] args) {
        try (var redis = new Jedis("localhost", 56379)) {
            var feed = new FeedStore(redis, "w12:a:");
            redis.del("w12:a:feed:1");
            for (long post = 101; post <= 105; post++) feed.push(1, post);
            feed.push(1, 104);                                   // a redelivered event

            List<String> first = feed.page(1, null, 2);
            System.out.println("page 1: " + first);
            feed.push(1, 106);                                   // a new post arrives
            Long cursor = Long.valueOf(first.getLast());
            List<String> second = feed.page(1, cursor, 2);
            System.out.println("page 2: " + second);
            System.out.println("page 3: " + feed.page(1, Long.valueOf(second.getLast()), 2));
            System.out.println("entries: " + redis.zcard("w12:a:feed:1"));
        }
    }
}
```

Start Redis with `docker run -d --name feed-redis -p 56379:6379 redis:8` (the port the code uses) and run the program with Jedis on the classpath:

```
page 1: [105, 104]
page 2: [103, 102]
page 3: [101]
entries: 6
```

The redelivered 104 left one entry. Post 106 arrived between page 1 and page 2, but page 2 still continues exactly after 104, because the cursor says "older than 104" rather than "skip 2 items". With an offset, page 2 would have started at position 2 of the new list, `[104, 103]`, showing 104 twice.

`ZREMRANGEBYRANK key 0 -801` removes everything except the 800 highest scores, which is the cap. In production, run `ZADD` and the trim in one `MULTI`/`EXEC` or a pipeline to save a round trip.
