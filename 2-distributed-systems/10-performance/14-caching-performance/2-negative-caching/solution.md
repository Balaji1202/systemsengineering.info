Caffeine's `expireAfter` takes an `Expiry` that can choose a lifetime per entry. `Expiry.creating` builds one from a function of the key and value:

```java
import com.github.benmanes.caffeine.cache.*;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.atomic.AtomicInteger;

// Caches "this user doesn't exist" too, but for a much shorter time than real users.
public class Negative {
    static final AtomicInteger DB_CALLS = new AtomicInteger();
    static final Map<Long, String> USERS = Map.of(1L, "ana", 2L, "ben");

    static Optional<String> findUser(long id) {
        DB_CALLS.incrementAndGet();
        return Optional.ofNullable(USERS.get(id));
    }

    public static void main(String[] args) {
        LoadingCache<Long, Optional<String>> users = Caffeine.newBuilder()
            .maximumSize(100_000)
            .expireAfter(Expiry.creating((Long id, Optional<String> user) ->
                user.isPresent() ? Duration.ofMinutes(10) : Duration.ofSeconds(5)))
            .build(Negative::findUser);

        for (int i = 0; i < 1_000; i++) users.get(999L);       // a missing user, asked for 1,000 times
        System.out.println("missing user, 1,000 lookups: " + DB_CALLS.get() + " database call(s)");

        var policy = users.policy().expireVariably().orElseThrow();
        users.get(1L);
        System.out.println("expires in: user 1 " + policy.getExpiresAfter(1L).orElseThrow()
            + ", user 999 " + policy.getExpiresAfter(999L).orElseThrow());
    }
}
```

```
missing user, 1,000 lookups: 1 database call(s)
expires in: user 1 PT9M59.999973541S, user 999 PT4.994280083S
```

One database call instead of 1,000.

The negative TTL is short because "doesn't exist" becomes "exists" when someone signs up or a record is created. With a 10-minute negative TTL, a user who just registered could get "not found" for 10 minutes. A few seconds is enough to absorb a burst or a scraper, and short enough that nobody notices. If you control the write path, also invalidate the key (`users.invalidate(id)`) when the record is created.

Also bound the cache's size (here `maximumSize(100_000)`): a scraper walking through millions of non-existent ids would otherwise fill memory with negative entries.
