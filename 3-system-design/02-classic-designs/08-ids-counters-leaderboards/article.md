# IDs, counters and leaderboards

Calling `UUID.randomUUID()` takes one line and no thought. In a system, **where IDs come from** shapes your indexes, your ordering guarantees and your failure modes. Counters ("1.2M views") and leaderboards ("you're #48,213") sound even simpler, and they're the classic hot-key problems.

These three small designs hide inside almost every larger one: the [URL shortener](info:url-shortener) needs unique numbers, the [news feed](info:news-feed) needs time-sortable post IDs, [chat](info:chat) needs per-conversation sequence numbers. We'll design them together for one product: a mobile game where every match gets an ID, every match replay has a view counter, and every season has a leaderboard.

## Requirements

**Functional:**

- Generate a unique ID for every match and every event, on many servers at once.
- Count views of match replays, shown on the replay page.
- Leaderboards (global, per season, per region): add points, show the top 100, a player's own rank, and their neighbors.

**Non-functional:**

- IDs are unique without a network call per ID (even when a clock jumps), roughly time-ordered, and fit a 64-bit `bigint`.
- View counts can be approximate and a few seconds stale; scores must not be lost or double-counted.
- Rank lookups in a few milliseconds, for tens of millions of players.

**Out of scope:** matchmaking, anti-cheat, and the game itself.

## Estimates

Assume 50 million players, 10 million daily active, 10 matches each per day:

| Quantity | Estimate |
|---|---|
| Matches (IDs, score updates) | 100M/day ≈ **1,200/s** average, ~10,000/s peak (evening, events) |
| Rank and top-100 reads | after every match, plus browsing: **~5,000/s** average |
| Players on the global board | **50 million** |
| A viral replay | **~20,000 views/s** on one replay, for an hour |

The conclusion: 10,000 IDs and score updates per second are easy for any scheme without a central call per request. The hard parts are the query "what's my rank among 50 million?" and the viral replay, a hot key with 20,000 updates per second **on one row**.

## API

```text
POST /v1/matches                          -> 201 {"match_id": 7409563870125412352, ...}
POST /v1/replays/{id}/views               -> 202            (fire and forget)
GET  /v1/replays/{id}                     -> {"views": 1204331, ...}
POST /v1/boards/{board}/scores            {"player": "p42", "points": 30, "event_id": "..."}   (internal)
GET  /v1/boards/{board}/top?limit=100
GET  /v1/boards/{board}/players/{player}  -> {"rank": 48213, "score": 1830, "around": [...]}
```

Score updates carry an `event_id` so that a retried or redelivered update is applied once ([Delivery semantics](info:delivery-semantics)).

## The core decision: the right structure for each question

Each problem has a naive answer that breaks in a specific way, and a structure that matches the query.

### IDs: Snowflake-style, time-ordered 64-bit IDs

The options:

- **A database sequence** (`GENERATED ALWAYS AS IDENTITY`): simple and ordered, but a round trip per ID, unless each server reserves blocks of 1,000, as in the URL shortener.
- **Random UUIDs (v4):** no coordination, but 128 bits, and random values scatter inserts across the whole B-tree instead of its rightmost page ([Indexes](info:indexes)).
- **Time-ordered UUIDs (v7)** and ULIDs: a millisecond timestamp followed by random bits. No coordination and index-friendly. Postgres 18 generates them with `uuidv7()`.
- **Snowflake-style 64-bit IDs:** `41 bits of milliseconds | 10 bits node ID | 12 bits sequence`. Unique per node per millisecond, sortable by time, a `bigint`, up to 4,096 IDs per millisecond per node and 1,024 nodes.

Match IDs live in `bigint` columns and sort by time, so we'll use a Snowflake-style generator. The interesting part is the clock. Wall clocks step backwards when NTP corrects them or a VM migrates ([Clocks](info:clocks)), and a generator that trusts the clock reissues timestamps it already used. The defense is to never let the timestamp go backwards:

```java
import java.util.*;
import java.util.concurrent.atomic.AtomicLong;
import java.util.function.LongSupplier;

public class Snowflake {
    static final long EPOCH = 1_767_225_600_000L;   // 2026-01-01T00:00:00Z
    static final int NODE_BITS = 10, SEQ_BITS = 12;
    static final long MAX_SEQ = (1L << SEQ_BITS) - 1;

    private final long nodeId;
    private final LongSupplier clock;
    private final boolean guardClock;
    private long lastMillis = -1;
    private long sequence = 0;

    Snowflake(long nodeId, LongSupplier clock, boolean guardClock) {
        if (nodeId < 0 || nodeId >= (1 << NODE_BITS)) throw new IllegalArgumentException("node id");
        this.nodeId = nodeId;
        this.clock = clock;
        this.guardClock = guardClock;
    }

    synchronized long nextId() {
        long now = clock.getAsLong();
        if (guardClock && now < lastMillis) {
            now = lastMillis;                  // the clock went backwards: keep the last timestamp
        }
        if (now == lastMillis) {
            sequence = (sequence + 1) & MAX_SEQ;
            if (sequence == 0) {               // 4,096 ids used in this millisecond
                now = lastMillis + 1;          // borrow the next millisecond
            }
        } else {
            sequence = 0;
        }
        lastMillis = now;
        return ((now - EPOCH) << (NODE_BITS + SEQ_BITS)) | (nodeId << SEQ_BITS) | sequence;
    }

    public static void main(String[] args) {
        // The clock steps back by 5 ms, with and without the guard.
        for (boolean guard : new boolean[] {false, true}) {
            var fakeNow = new AtomicLong(System.currentTimeMillis());
            var gen = new Snowflake(7, fakeNow::get, guard);
            var seen = new HashSet<Long>();
            int duplicates = 0;
            for (int ms = 0; ms < 20; ms++) {
                if (ms == 10) fakeNow.addAndGet(-5);     // NTP steps the clock back
                for (int i = 0; i < 100; i++) {
                    if (!seen.add(gen.nextId())) duplicates++;
                }
                fakeNow.incrementAndGet();
            }
            System.out.printf("clock stepped back 5 ms, guard %-5s: %d duplicate ids%n", guard, duplicates);
        }
        System.out.printf("41 bits of milliseconds last %.0f years%n", Math.pow(2, 41) / 1000 / 86400 / 365.25);
    }
}
```

```
clock stepped back 5 ms, guard false: 500 duplicate ids
clock stepped back 5 ms, guard true : 0 duplicate ids
41 bits of milliseconds last 70 years
```

When the clock stepped back 5 ms, the unguarded generator reissued 500 IDs it had already handed out: five milliseconds of 100 IDs each. The guarded one kept using its last timestamp and produced none. Speed is never the issue: one node can issue 4,096 IDs per millisecond without leaving memory.

Two more things make it safe in production:

- **Unique node IDs.** Two processes with the same node ID generate the same IDs. Hand node IDs out as [leases](info:workers-leases) from a Postgres table; a process that can't renew its lease stops issuing IDs before it expires.
- **Restarts.** A restarted process has forgotten `lastMillis`. Persist the last timestamp with the lease, or wait until the clock passes it.

Not every ID needs to be global. When you need **gapless order within a scope** (message 1, 2, 3 in one chat), use a counter owned by that scope's single writer, as in [Chat](info:chat).

### Counters: shard the hot key

Every view of the viral replay is `UPDATE replays SET views = views + 1 WHERE id = ?`. All of them want the same row lock, so they run one at a time. `HotCounter.java` runs 32 clients each doing 500 increments, first on one row, then spread over 16 rows of the same counter (a **sharded counter**: increment a random shard, sum the shards to read). It needs the PostgreSQL JDBC driver (`org.postgresql:postgresql:42.7.15`) and your `se-postgres` container, with the password in `PGPASSWORD`:

```java
import java.sql.*;
import java.util.*;
import java.util.concurrent.*;

public class HotCounter {
    static final int CLIENTS = 32, INCREMENTS_PER_CLIENT = 500;

    static Connection connect() throws SQLException {
        return DriverManager.getConnection("jdbc:postgresql://localhost:5432/postgres",
                "postgres", System.getenv("PGPASSWORD"));
    }

    static double run(int shards) throws Exception {
        try (var c = connect(); var st = c.createStatement()) {
            st.execute("DROP TABLE IF EXISTS view_counts");
            st.execute("CREATE TABLE view_counts (video_id bigint, shard int, n bigint NOT NULL, "
                    + "PRIMARY KEY (video_id, shard))");
            st.execute("INSERT INTO view_counts SELECT 1, s, 0 FROM generate_series(0, " + (shards - 1) + ") s");
        }
        var start = new CountDownLatch(1);
        var futures = new ArrayList<Future<?>>();
        long t0;
        try (var pool = Executors.newFixedThreadPool(CLIENTS)) {
            for (int i = 0; i < CLIENTS; i++) {
                futures.add(pool.submit(() -> {
                    try (var c = connect();
                         var ps = c.prepareStatement(
                                 "UPDATE view_counts SET n = n + 1 WHERE video_id = 1 AND shard = ?")) {
                        start.await();
                        var rnd = ThreadLocalRandom.current();
                        for (int k = 0; k < INCREMENTS_PER_CLIENT; k++) {
                            ps.setInt(1, rnd.nextInt(shards));
                            ps.executeUpdate();
                        }
                    }
                    return null;
                }));
            }
            Thread.sleep(500);                       // let every client connect first
            t0 = System.nanoTime();
            start.countDown();
            for (var f : futures) f.get();
        }
        double secs = (System.nanoTime() - t0) / 1e9;
        try (var c = connect();
             var rs = c.createStatement().executeQuery("SELECT sum(n) FROM view_counts WHERE video_id = 1")) {
            rs.next();
            if (rs.getLong(1) != (long) CLIENTS * INCREMENTS_PER_CLIENT) throw new AssertionError("lost updates");
        }
        return CLIENTS * INCREMENTS_PER_CLIENT / secs;
    }

    public static void main(String[] args) throws Exception {
        for (int shards : new int[] {1, 16}) {
            run(shards);                             // warm-up
            System.out.printf("%2d shard(s): %,8.0f increments/s, total correct%n", shards, run(shards));
        }
    }
}
```

A typical run against `postgres:18` in Docker on the same laptop:

```
 1 shard(s):    1,079 increments/s, total correct
16 shard(s):    7,972 increments/s, total correct
```

One row topped out around 1,000 increments per second, all waiting on the same lock. Sixteen rows gave about 7 times the throughput, and the sum is still exact. (The [Contention](info:contention) deep dive explains why, if you want to go further.)

Even 8,000 per second isn't 20,000, and a view count doesn't deserve a database write per view. The better answer is to **aggregate before writing**: `INCR` in [Redis](info:redis) (on the order of 100,000 simple operations per second per node), or count in memory in each API instance and flush `+N` every second. A crash loses a second of views, which is fine for "1.2M". State the accuracy requirement out loud: "exact" is rarely needed for views and always costs more.

### Leaderboards: a sorted set

Top 100 is easy in any database with an index on the score. **A player's rank** is the hard query: in SQL it's "count the players with a higher score", which reads a large part of the index. A Redis **sorted set** keeps members ordered by score in a skip list that also records how many elements each link skips, so the rank of any member is a logarithmic walk.

`Leaderboard.java` loads 1 million players with random scores into both Postgres and a Redis sorted set and times the queries. It adds Jedis (`redis.clients:jedis:8.1.0`) and needs `se-redis` too:

```java
import java.sql.*;
import java.util.*;
import redis.clients.jedis.Jedis;
import redis.clients.jedis.params.ZRangeParams;

public class Leaderboard {
    static final String KEY = "board:demo";
    static final int PLAYERS = 1_000_000;

    interface Query { void run(int i) throws Exception; }

    static String timed(int runs, Query q) throws Exception {
        long[] t = new long[runs];
        for (int i = 0; i < runs; i++) {
            long s = System.nanoTime();
            q.run(i);
            t[i] = System.nanoTime() - s;
        }
        Arrays.sort(t);
        return String.format("p50 %8.3f ms   p99 %8.3f ms", t[runs / 2] / 1e6, t[runs * 99 / 100] / 1e6);
    }

    public static void main(String[] args) throws Exception {
        String url = "jdbc:postgresql://localhost:5432/postgres";
        try (Connection db = DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD"));
             Jedis redis = new Jedis("localhost", 6379)) {

            try (Statement st = db.createStatement()) {
                st.execute("DROP TABLE IF EXISTS scores");
                st.execute("CREATE TABLE scores (player_id bigint PRIMARY KEY, score bigint NOT NULL)");
                st.execute("INSERT INTO scores SELECT g, (random() * 10000000)::bigint "
                        + "FROM generate_series(1, " + PLAYERS + ") g");
                st.execute("ANALYZE scores");
            }

            redis.del(KEY);
            try (Statement st = db.createStatement();
                 ResultSet rs = st.executeQuery("SELECT player_id, score FROM scores")) {
                var pipe = redis.pipelined();
                while (rs.next()) pipe.zadd(KEY, rs.getLong(2), "p" + rs.getLong(1));
                pipe.sync();
            }
            System.out.printf("loaded %,d players; Redis memory for the key: %d MB%n",
                    redis.zcard(KEY), redis.memoryUsage(KEY, 0) / 1_000_000);

            var rnd = new Random(1);
            System.out.println("Redis  top 100 (ZRANGE ... REV)   : "
                    + timed(1000, i -> redis.zrangeWithScores(KEY, ZRangeParams.zrangeParams(0, 99).rev())));
            System.out.println("Redis  rank of a player (ZREVRANK): "
                    + timed(1000, i -> redis.zrevrank(KEY, "p" + (1 + rnd.nextInt(PLAYERS)))));
            System.out.println("Redis  add points (ZINCRBY)       : "
                    + timed(1000, i -> redis.zincrby(KEY, 10, "p" + (1 + rnd.nextInt(PLAYERS)))));

            var top = db.prepareStatement("SELECT player_id, score FROM scores ORDER BY score DESC LIMIT 100");
            var rank = db.prepareStatement(
                    "SELECT count(*) + 1 FROM scores WHERE score > (SELECT score FROM scores WHERE player_id = ?)");
            Query topQ = i -> { try (var rs = top.executeQuery()) { while (rs.next()) { } } };
            Query rankQ = i -> {
                rank.setLong(1, 1 + rnd.nextInt(PLAYERS));
                try (var rs = rank.executeQuery()) { rs.next(); }
            };

            try (Statement st = db.createStatement()) {
                st.execute("CREATE INDEX scores_score ON scores (score)");
                st.execute("VACUUM ANALYZE scores");
            }
            System.out.println("Postgres top 100, index on score  : " + timed(1000, topQ));
            System.out.println("Postgres rank, index on score     : " + timed(50, rankQ));

            redis.del(KEY);
        }
    }
}
```

A typical run, with `postgres:18` and `redis:8` in Docker on the same laptop (times include the round trip from Java):

```
loaded 1,000,000 players; Redis memory for the key: 24 MB
Redis  top 100 (ZRANGE ... REV)   : p50    0.090 ms   p99    0.305 ms
Redis  rank of a player (ZREVRANK): p50    0.059 ms   p99    0.145 ms
Redis  add points (ZINCRBY)       : p50    0.059 ms   p99    0.380 ms
Postgres top 100, index on score  : p50    0.186 ms   p99    0.500 ms
Postgres rank, index on score     : p50   12.710 ms   p99   31.521 ms
```

How to read it:

- **Top 100 is easy in both** once Postgres has an index on the score (0.19 ms). Don't add Redis for that alone.
- **Rank is the hard query.** Even with the index, Postgres counts every entry above the player: 13 ms at 1 million players, growing linearly, so hundreds of milliseconds at 50 million. Redis answers in 0.06 ms, the cost of the round trip, almost independent of size. Updates (`ZINCRBY`) cost the same.
- **Memory is small:** about 24 MB for a million short member names. Longer names cost more; measure with your data. Even several times that, 50 million players fit in a few GB.

A data structure that matches the query beats tuning the wrong one.

## Data model

```sql
CREATE TABLE node_leases (
    node_id     int PRIMARY KEY CHECK (node_id BETWEEN 0 AND 1023),
    holder      text,
    expires_at  timestamptz,
    last_millis bigint NOT NULL DEFAULT 0
);

CREATE TABLE scores (
    board       text NOT NULL,              -- 'global', 'season-12', 'season-12-eu'
    player_id   bigint NOT NULL,
    score       bigint NOT NULL,
    achieved_at timestamptz NOT NULL,
    PRIMARY KEY (board, player_id)
);

CREATE TABLE applied_score_events (        -- makes score updates idempotent
    event_id    uuid PRIMARY KEY
);

CREATE TABLE replay_view_counts (           -- flushed every few seconds
    replay_id   bigint NOT NULL,
    shard       int NOT NULL,
    views       bigint NOT NULL,
    PRIMARY KEY (replay_id, shard)
);
```

In Redis, one sorted set per board (`board:season-12`), player IDs as members. **Postgres is the source of truth; Redis is the serving copy**, rebuilt when lost.

**Ties.** Two players with 1,830 points: who ranks higher? Define it, or ranks will flicker. A common rule is "whoever got there first", encoded into the sorted-set score: `score × 2^23 + (2^23 − seconds since the season started)`. 2^23 seconds is about 97 days, enough for a season, and the result stays exact in a Redis score's 53 bits of precision (it's a `double`) while scores stay below 2^30.

## Architecture

![IDs, counters and leaderboards architecture](ids-counters-leaderboards-architecture.svg)

- **Score service.** Game servers report match results. The score service gives the match a Snowflake ID and, in one transaction, updates `scores`, inserts the `event_id` into `applied_score_events` (a duplicate fails the insert, so the update is skipped), and writes an [outbox](info:outbox) row.
- **Leaderboard updater.** Reads the outbox and applies `ZADD` with the new total (naturally idempotent, unlike `ZINCRBY`) to each affected board.
- **Leaderboard API.** Read-only, straight from Redis: `ZRANGE ... REV` for the top 100, `ZREVRANK` for a rank, and `ZRANGE` around that rank for neighbors.
- **View counters** (not in the diagram): API instances count views in memory, flush `+N` every few seconds to Redis with `INCRBY`, and a job copies totals to Postgres every minute.

## Deep dives

**Billions of players.** One sorted set on one Redis node holds tens of millions of members comfortably. Beyond that, partition by **score range** (a rank is "players in higher bands" plus the rank within the band), or keep exact ranks only for the top 100,000 and show **percentiles** ("top 3%") for everyone else, from a histogram of scores. Nobody needs to know they're exactly #48,213,571.

**Seasons and regions.** More sorted sets. One event updates several boards (global, season, region), each idempotently. Old seasons are frozen: snapshot them to Postgres and delete the set.

**Rebuilding after Redis loss.** Persistence (AOF) shortens the gap, but plan for a full rebuild: stream the board's `scores` in batches and `ZADD` them through a pipeline. Time it for your largest board, and decide what the API shows meanwhile.

**UUIDv7 or Snowflake?** UUIDv7 needs no node IDs or leases, at 128 bits. Snowflake fits in 64 bits and orders more tightly, but needs node-ID management. UUIDv7 is the simpler default for most entities; Snowflake earns its keep when IDs are everywhere (events, messages) and 8 bytes per ID matter.

**IDs leak information.** Time-ordered IDs reveal when something was created; sequential ones reveal volume. Keep them out of public URLs where that matters (see the scrambled codes in the [URL shortener](info:url-shortener)).

## Failure modes

| Failure | Effect | Mitigation |
|---|---|---|
| Clock steps backwards | Duplicate IDs | Never move the timestamp backwards; monitor clock offset; persist the last timestamp |
| Two processes with the same node ID | Duplicate IDs | Node IDs from expiring leases; stop issuing when the lease can't be renewed |
| Redis loses the sorted sets | No ranks | Rebuild from Postgres; serve stale or "updating" in between |
| Duplicate score event | Points counted twice | `event_id` unique constraint, applied in the same transaction |
| Viral replay | Hot row, slow writes | Aggregate in memory, flush `+N`; shard the counter |
| Crash before a counter flush | A few seconds of views lost | Accepted, by requirement |

## Trade-offs

- **Ordered vs. random IDs:** index locality and sortability vs. leaking creation time and volume.
- **Exact vs. approximate counts:** a write per event vs. batched, slightly stale numbers.
- **Redis speed vs. Postgres durability:** keep both; Postgres is the truth, Redis serves.
- **Exact ranks for everyone vs. percentiles for the tail:** cost grows with precision nobody looks at.

## In the interview

**The first five minutes.** Clarify which of the three you're designing. Estimate: 1,000 to 10,000 IDs and score updates per second, 50 million players, one replay at 20,000 views per second. Say the conclusion: "nothing central per request; the hard parts are the clock for IDs, the hot key for counters, and the rank query for leaderboards."

**A 45-minute plan.** Requirements and numbers (0 to 5 minutes); IDs and the clock (5 to 15); hot counters (15 to 22); leaderboards and the rank query, with the drawing (22 to 33); the interviewer's deep dives (33 to 40); failure modes and trade-offs (40 to 45).

**Three deep dives to expect:**

1. The clock goes backwards, or two nodes get the same node ID.
2. One counter gets 20,000 increments per second.
3. A player's rank among 50 million, and what happens when Redis dies.

**Trade-offs to name:** ordered vs. random IDs, exact vs. approximate counts, Redis as a cache of the truth.

**Common mistakes:**

- Random UUIDv4 primary keys without mentioning index locality.
- A Snowflake design that never mentions clocks or node-ID assignment.
- `SELECT count(*) WHERE score > ?` as the rank query at 50 million rows.
- Treating Redis as the only copy of the scores.

## Summary

- Time-ordered IDs (Snowflake, UUIDv7) need no coordination per ID and suit B-tree indexes; the generator never moves its timestamp backwards, and node IDs come from leases.
- A hot counter serializes on one row: shard it, or better, aggregate in memory or Redis and write `+N` periodically.
- Top N is easy with an index; a player's rank isn't. A Redis sorted set answers rank in a fraction of a millisecond, independent of size.
- Keep the truth in Postgres with idempotent, event-ID-keyed updates, and treat Redis as a rebuildable serving copy.
- At huge scale, give exact ranks to the top and percentiles to everyone else.
