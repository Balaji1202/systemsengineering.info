importance: 4

---

# Find the tenant leaks

All of these snippets come from one multi-tenant app whose tables are protected by the RLS policy from the article. Each one can still leak data across tenants, or break isolation another way. Find the problem in each and say how to fix it.

```java
// 1. Monthly report, cached for an hour
String key = "report:" + month;
String cached = redis.get(key);
```

```java
// 2. Nightly export job, run by the scheduler
try (Connection c = DriverManager.getConnection(url, "postgres", ownerPassword)) {
    exportTickets(c, job.tenantId());   // SELECT ... FROM tickets WHERE tenant_id = ?
}
```

```java
// 3. A request filter, run once per request
try (var st = conn.createStatement()) {
    st.execute("SET app.tenant_id = '" + session.tenantId() + "'");
}
```

```java
// 4. Agent tool exposed to the model
record ExportArgs(String tenantId, String format) {}
byte[] exportTickets(ExportArgs args) { ... }
```

```java
// 5. Semantic search for the assistant
List<Chunk> hits = vectorIndex.search(embedding, 10);
return hits.stream().filter(h -> h.tenantId().equals(ctx.tenantId())).toList();
```
