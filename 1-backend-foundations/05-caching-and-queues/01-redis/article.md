# Redis

A Java service can keep a `Map` of recent results in memory because it's fast. But each instance has its own map, and a restart empties it. Now imagine that map lived on a server that **every** instance of your backend could read and write at the same time, with each operation taking a fraction of a millisecond. That's Redis.

Redis isn't a database in the way PostgreSQL is. It's a server that holds data structures in RAM and lets many clients work on them safely. Teams use it for caches, sessions, rate limiters, leaderboards, job queues, and small pieces of state shared between servers. This chapter uses it for all of those, so this article covers how it works: why it's fast, which data structures it offers, and how it loses data.

## The design choices that explain everything

Two choices explain almost all of Redis's behavior.

**The data lives in memory.** Reads and writes touch RAM, not disk, which is why a command takes microseconds of server time. It's also why capacity is limited by memory, and why you must decide what happens when memory fills up.

**Commands run one at a time.** Redis executes each command from start to finish before it starts the next one. It's an event loop, the design from [threads and event loops](info:threads-event-loops): one thread, with `epoll` telling it which client connections have data. (Recent versions can use extra threads for network I/O, but commands still execute one at a time.) You can see the mechanism in the server info:

```bash
docker exec se-redis redis-cli INFO server | grep multiplexing
```

```
multiplexing_api:epoll
```

That single design has two big consequences.

### Every command is atomic

No two commands overlap, so each one is **atomic**. `INCR hits` reads the number, adds one and writes it back, and no other client can sneak in between. Compare that with reading the value in one command and writing it in another. Here 50 threads each add 1 to two counters, 100 times, once with `INCR` and once with `GET` followed by `SET`. The program uses Jedis, a Java client for Redis; [Jedis](info:redis#jedis) below shows how to add it and run the examples:

```java
import redis.clients.jedis.JedisPool;
import redis.clients.jedis.JedisPoolConfig;
import java.util.concurrent.Executors;

public class Counter {
    public static void main(String[] args) {
        var config = new JedisPoolConfig();
        config.setMaxTotal(50);                                   // up to 50 connections at once
        try (var pool = new JedisPool(config, "localhost", 6379)) {
            try (var r = pool.getResource()) { r.del("hits:incr", "hits:getset"); }

            try (var threads = Executors.newVirtualThreadPerTaskExecutor()) {
                for (int t = 0; t < 50; t++) {
                    threads.submit(() -> {
                        try (var r = pool.getResource()) {        // borrow a connection, return it at the end
                            for (int i = 0; i < 100; i++) {
                                r.incr("hits:incr");              // read, add and write in one command

                                String v = r.get("hits:getset");  // read in one command...
                                int n = v == null ? 0 : Integer.parseInt(v);
                                r.set("hits:getset", String.valueOf(n + 1));   // ...write in another
                            }
                        }
                    });
                }
            }                                                     // close() waits for every task

            try (var r = pool.getResource()) {
                System.out.println("INCR      : " + r.get("hits:incr"));
                System.out.println("GET + SET : " + r.get("hits:getset"));
            }
        }
    }
}
```

```
INCR      : 5000
GET + SET : 325
```

`INCR` counted all 5,000 increments. The `GET` plus `SET` version lost about 94% of them: two threads read the same value, both add one, and both write the same result. It's the **lost update** from [isolation levels](info:isolation), and Redis doesn't protect you from it across separate commands. The count varies from run to run; it's never 5,000. When you need several steps to happen as one, use a single command that does them all, or a Lua script, which Redis also runs without interruption. [Rate limiting](info:rate-limiting) depends on exactly that.

### A slow command blocks everybody

The other side of "one at a time" is that a slow command makes every other client wait. The classic offender is `KEYS pattern`, which walks the entire keyspace in one go. This program loads 500,000 keys, then runs `KEYS` while a second connection sends `PING` every millisecond and remembers the slowest reply:

```java
import redis.clients.jedis.Jedis;
import redis.clients.jedis.params.ScanParams;
import java.util.concurrent.atomic.AtomicBoolean;

public class KeysVsScan {
    public static void main(String[] args) throws Exception {
        try (var redis = new Jedis("localhost", 6379)) {
            var p = redis.pipelined();                              // send 500,000 SETs without waiting for each reply
            for (int i = 0; i < 500_000; i++) p.set("user:" + i, "x");
            p.sync();

            // a second connection pings every millisecond and remembers the slowest reply
            long[] slowest = {0};
            var running = new AtomicBoolean(true);
            var pinger = Thread.ofVirtual().start(() -> {
                try (var other = new Jedis("localhost", 6379)) {
                    while (running.get()) {
                        long t = System.nanoTime();
                        other.ping();
                        slowest[0] = Math.max(slowest[0], System.nanoTime() - t);
                        Thread.sleep(1);
                    }
                } catch (InterruptedException e) { /* done */ }
            });
            Thread.sleep(500);

            slowest[0] = 0;
            long t = System.nanoTime();
            int n = redis.keys("user:*").size();                     // one command walks the whole keyspace
            System.out.printf("KEYS: %d keys, %d ms, slowest PING meanwhile %d ms%n",
                    n, (System.nanoTime() - t) / 1_000_000, slowest[0] / 1_000_000);

            slowest[0] = 0;
            t = System.nanoTime();
            int count = 0, calls = 0;
            String cursor = ScanParams.SCAN_POINTER_START;           // "0"
            var params = new ScanParams().match("user:*").count(1000);
            do {
                var page = redis.scan(cursor, params);               // about 1,000 keys per call, plus a cursor
                count += page.getResult().size();
                cursor = page.getCursor();
                calls++;
            } while (!cursor.equals("0"));                           // "0" again means the scan is complete
            System.out.printf("SCAN: %d keys in %d calls, %d ms, slowest PING meanwhile %d ms%n",
                    count, calls, (System.nanoTime() - t) / 1_000_000, slowest[0] / 1_000_000);
            running.set(false);
            pinger.join();
        }
    }
}
```

A typical run on a laptop, with Redis in Docker:

```
KEYS: 500000 keys, 161 ms, slowest PING meanwhile 73 ms
SCAN: 500000 keys in 500 calls, 447 ms, slowest PING meanwhile 3 ms
```

A `PING` normally takes well under a millisecond. While `KEYS` ran, one waited 73 ms, and so did every other client of that server. On a bigger keyspace or a busier machine the stall grows with it; with ten million keys it's seconds. `SCAN` does the same job in 500 small steps, each returning a cursor to continue from. It took longer in total, but nobody else waited more than a few milliseconds.

```warn header="No O(N) commands in production"
Never run `KEYS *` against a production Redis. The same goes for reading a huge collection in one command, such as `SMEMBERS` on a set with millions of members or `HGETALL` on a giant hash. Use `SCAN`, `SSCAN` and `HSCAN`, and keep collections small enough to read in one go.
```

## Jedis

The examples use **Jedis**, a small, synchronous Redis client for Java. With Maven:

```xml
<dependency>
    <groupId>redis.clients</groupId>
    <artifactId>jedis</artifactId>
    <version>8.1.0</version>
</dependency>
```

To run the single-file examples, put the Jedis jar and its dependencies (`commons-pool2` and `slf4j-api`) in a `lib` folder, the same way you added the PostgreSQL driver in [SQL from Java](info:sql-from-java), and run `java -cp 'lib/*' Counter.java`. SLF4J prints a warning that it has no logger; it's harmless.

A `Jedis` object is one TCP connection, and it isn't safe to share between threads. A `JedisPool` keeps several connections; each thread borrows one with `getResource()` and returns it by closing it, so always use try-with-resources. If you've used a database pool such as HikariCP (see [connection pools](https://balaji1202.github.io/java.info/connection-pool.html)), it's the same idea, and the same traps apply. The pool's size matters more than you'd expect; [caching patterns](info:caching-patterns) shows how much.

```smart header="JedisPool or RedisClient"
Jedis 8 also offers `RedisClient`, which hides the pool behind one thread-safe object, and it marks `JedisPool` as deprecated, so the compiler prints a deprecation warning for these examples. They still compile and run. We use `JedisPool` because borrowing a connection explicitly makes the pool visible, and the pool is where several of this chapter's failures happen. `RedisClient` has the same kind of pool inside, with the same default size of 8.
```

## Data structures: more than key-value

`SET` and `GET` work with strings. The real power of Redis is its other types, each a small ready-made solution. Try them in `redis-cli` (`docker exec -it se-redis redis-cli`):

```
> SET greeting hello EX 30            # a string that expires in 30 seconds
OK
> TTL greeting
(integer) 30
> HSET user:1 name ada plan pro       # a hash: a small object with fields
(integer) 2
> HGETALL user:1
1) "name"
2) "ada"
3) "plan"
4) "pro"
> ZADD board 100 ada 250 lin 175 sam  # a sorted set: members ordered by score
(integer) 3
> ZRANGE board 0 2 REV WITHSCORES
1) "lin"
2) "250"
3) "sam"
4) "175"
5) "ada"
6) "100"
> LPUSH emails welcome receipt        # a list used as a queue: push on the left...
(integer) 2
> RPOP emails                         # ...pop on the right
"welcome"
> SADD liked:post:7 ada lin ada       # a set: duplicates are ignored
(integer) 2
```

What each type is good for:

- **String**: a value, a counter (`INCR`), a flag, a serialized JSON document.
- **Hash**: an object with fields, such as a user profile or a rate limiter's state.
- **List**: a simple queue or a "last N items" list.
- **Set**: unique members: who liked a post, which tags an item has.
- **Sorted set**: members ranked by a score. Leaderboards, "most recent N", and the sliding-window limiter in [rate limiting](info:rate-limiting).
- **Stream**: an append-only log with consumer groups and acknowledgments. [Message queues](info:message-queues) uses one.

Picking the right structure is most of the skill. "The top ten players" is one command on a sorted set; on plain keys and values it's a full scan and a sort in your application.

Name keys with colon-separated parts, from general to specific: `user:1`, `item:42:en`, `rl:bucket:api-key-7`. Redis doesn't care, but people reading `SCAN` output and dashboards do.

## Expiry and eviction

A key can have a **TTL** (time to live): `SET ... EX 30`, or `EXPIRE key 30` afterwards. Redis deletes it once the time is up. TTLs are the simplest way to keep a cache fresh and bounded.

When memory reaches the configured `maxmemory` limit, the **eviction policy** decides what happens next:

- `allkeys-lru` evicts the least recently used keys to make room. Right for a cache.
- `allkeys-lfu` evicts the least frequently used keys. Also good for a cache with stable hot keys.
- `volatile-lru`, `volatile-lfu` and friends only evict keys that have a TTL.
- `noeviction` refuses writes when memory is full. Right for data you must not lose, but then your application has to handle the errors.

Let's watch both kinds. Don't experiment on `se-redis` (changing its memory limit would surprise your later self); start a throwaway server:

```bash
docker run -d --name redis-lab -p 6380:6379 redis:8
```

This program sets a 10 MB limit, picks a policy, and writes 200,000 values of 100 bytes each, which is far more than fits:

```java
import redis.clients.jedis.Jedis;
import redis.clients.jedis.exceptions.JedisDataException;

public class Eviction {
    public static void main(String[] args) {
        String policy = args[0];                                  // allkeys-lru or noeviction
        try (var redis = new Jedis("localhost", 6380)) {
            redis.flushAll();
            redis.configResetStat();                              // zero evicted_keys from an earlier run
            redis.configSet("maxmemory", "10mb");
            redis.configSet("maxmemory-policy", policy);
            String value = "v".repeat(100);
            int ok = 0, failed = 0;
            String firstError = null;
            for (int i = 0; i < 200_000; i++) {
                try {
                    redis.set("item:" + i, value);
                    ok++;
                } catch (JedisDataException e) {                  // Redis answered with an error
                    failed++;
                    if (firstError == null) firstError = e.getMessage();
                }
            }
            String evicted = redis.info("stats").lines()
                    .filter(l -> l.startsWith("evicted_keys:")).findFirst().orElseThrow();
            System.out.printf("%s: %d writes ok, %d failed, %d keys kept, %s%n",
                    policy, ok, failed, redis.dbSize(), evicted);
            if (firstError != null) System.out.println("first error: " + firstError);
        }
    }
}
```

```
allkeys-lru: 200000 writes ok, 0 failed, 54484 keys kept, evicted_keys:145354
noeviction: 56042 writes ok, 143958 failed, 56042 keys kept, evicted_keys:0
first error: OOM command not allowed when used memory > 'maxmemory'.
```

With `allkeys-lru`, every write succeeded and Redis quietly threw away the oldest keys. With `noeviction`, Redis stopped accepting writes once it was full, and every later `SET` failed.

```warn header="Check the eviction policy"
The `redis:8` image starts with `maxmemory-policy noeviction`. A cache left on that default fills up, and then every cache write throws an error. A queue on an evicting policy has the opposite problem: it silently loses jobs. Set the policy deliberately for what the server holds.
```

## Persistence: can Redis lose data?

What survives a restart depends on configuration. Redis has two mechanisms:

- **RDB snapshots** write the whole dataset to disk every so often. They're compact and fast to load, but you lose everything written since the last snapshot.
- **The AOF (append-only file)** logs every write command, the same idea as PostgreSQL's write-ahead log from [how PostgreSQL stores data](info:postgres-storage). The `appendfsync` setting decides how often the log is flushed to disk: `always` (safest, slowest), `everysec` (the default, risking about one second of writes), or `no` (leave it to the operating system).

Many setups use both; pure caches often use neither. Here's the harshest test, a `kill -9` (which is what `docker kill` sends) and a restart, once with no persistence and once with an AOF flushed on every write:

```bash
docker run -d --name redis-nop -p 6381:6379 redis:8 redis-server --save "" --appendonly no
docker run -d --name redis-aof -p 6382:6379 redis:8 redis-server --appendonly yes --appendfsync always

docker exec redis-nop redis-cli SET cart:42 "3 items"
docker kill redis-nop && docker start redis-nop
docker exec redis-nop redis-cli GET cart:42       # prints an empty line: the cart is gone

docker exec redis-aof redis-cli SET cart:42 "3 items"
docker kill redis-aof && docker start redis-aof
docker exec redis-aof redis-cli GET cart:42       # 3 items
```

Remove the lab servers afterwards with `docker rm -f redis-lab redis-nop redis-aof`.

So the question to ask about every piece of data you put in Redis is: **if it vanished right now, could I rebuild it from somewhere else?** If yes, as with a cache, losing it costs performance and nothing more. If no, as with the only copy of a job queue or a session, you need persistence and replication, or a different store.

## What Redis is not

Redis isn't a replacement for your main database. Its queries are limited to what each data structure offers, everything must fit in memory, and its durability guarantees are weaker than PostgreSQL's. The pattern you'll use again and again is: **PostgreSQL is the source of truth, and Redis is a fast, disposable copy or helper.** Spring's cache abstraction can put a Redis cache behind an annotation, as [Caching](https://balaji1202.github.io/java.info/caching.html) shows; this chapter works with Redis directly, so you can see what happens underneath.

## Summary

- Redis is an in-memory server of data structures that many application instances share. Commands take microseconds of server time.
- Commands run one at a time, so each command is atomic. Several separate commands are not: `GET` then `SET` loses updates, while `INCR` or a Lua script doesn't.
- The same design means a slow command blocks every client. Use `SCAN`, never `KEYS`, and keep collections small.
- Pick the data structure that fits: hashes for objects, sorted sets for rankings and time windows, lists and streams for queues.
- TTLs keep caches bounded. The eviction policy decides what happens when memory is full: `allkeys-lru` for a cache, `noeviction` for data you can't lose.
- Persistence is configurable: RDB snapshots, an append-only file, both, or neither. Ask whether each piece of data could be rebuilt if Redis lost it.
- Use Jedis through a pool, and always return connections with try-with-resources.
