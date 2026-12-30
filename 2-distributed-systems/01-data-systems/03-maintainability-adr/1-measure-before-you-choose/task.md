importance: 5

---

# Measure before you choose

Reproduce the feed measurement from the article.

1. In your `shop` database, create an `activity_events` table (`id`, `user_id`, `kind`, `created_at`) with 5 million rows spread over 10,000 users, and an index on `(user_id, created_at)`.
2. Write `FeedBench.java` that copies the events of users 1 to 200 into Redis sorted sets (`feed:<user>`), then measures p50 and p99 of "the last 20 events" for those 200 users, in Postgres and in Redis. Warm up before measuring.
3. Write the result as two sentences you could paste into an ADR. Record what you ran it on.

Use the PostgreSQL JDBC driver and Jedis:

```xml
<dependency>
  <groupId>org.postgresql</groupId>
  <artifactId>postgresql</artifactId>
  <version>42.7.15</version>
</dependency>
<dependency>
  <groupId>redis.clients</groupId>
  <artifactId>jedis</artifactId>
  <version>8.1.0</version>
</dependency>
```
