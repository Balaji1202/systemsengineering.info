`ZINCRBY` adds to a member's score, creating the member if it's missing, so each round is one command. `ZRANGE ... REV` reads the members from the highest score down, and `ZREVRANK` gives a member's zero-based position in that order.

```java
import redis.clients.jedis.Jedis;
import redis.clients.jedis.params.ZRangeParams;

public class Leaderboard {
    public static void main(String[] args) {
        try (var redis = new Jedis("localhost", 6379)) {
            redis.del("board:weekly");
            redis.zincrby("board:weekly", 120, "ada");     // adds the member if it's missing
            redis.zincrby("board:weekly", 300, "lin");
            redis.zincrby("board:weekly", 90, "sam");
            redis.zincrby("board:weekly", 250, "ada");     // ada plays again: 370 in total
            redis.zincrby("board:weekly", 40, "kim");

            for (var t : redis.zrangeWithScores("board:weekly", ZRangeParams.zrangeParams(0, 2).rev())) {
                System.out.println(t.getElement() + " " + (long) t.getScore());
            }
            System.out.println("sam's rank: " + (redis.zrevrank("board:weekly", "sam") + 1));
        }
    }
}
```

```
ada 370
lin 300
sam 90
sam's rank: 3
```

Both reads cost O(log N) plus the number of members returned, so they stay fast with millions of players. For a weekly board, put the week in the key (`board:2026-w52`) and give it a TTL of a few weeks, so old boards clean themselves up.
