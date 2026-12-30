importance: 4

---

# Fail fast when the pool is empty

Configure a HikariCP pool with 2 connections and a 250 ms `connectionTimeout`. Start 3 concurrent requests that each hold a connection for one second (`SELECT pg_sleep(1)`).

What do you expect each request to see, and after how long? Run it and check. Then explain what would happen with the default timeout of 30 seconds during an overload.
