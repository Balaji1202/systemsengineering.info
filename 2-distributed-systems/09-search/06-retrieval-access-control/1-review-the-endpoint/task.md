importance: 5

---

# Review the endpoint

A teammate opens a pull request for a search endpoint in a multi-tenant assistant. The service connects to Postgres as the table owner. Find every access-control problem and say how to fix each one.

```java
// POST /search  {"tenantId": 7, "question": "...", "k": 10}
List<Chunk> search(SearchRequest req, User user) throws SQLException {
    String vector = embeddings.embed(req.question());
    List<Chunk> hits = new ArrayList<>();
    try (var ps = conn.prepareStatement(
            "SELECT id, tenant_id, allowed_groups, title, body FROM chunks " +
            "WHERE tenant_id = " + req.tenantId() + " " +
            "ORDER BY embedding <=> ?::vector LIMIT ?")) {
        ps.setString(1, vector);
        ps.setInt(2, req.k());
        try (var rs = ps.executeQuery()) {
            while (rs.next()) hits.add(Chunk.from(rs));
        }
    }
    log.info("search {} returned {}", req.question(), hits);
    var visible = hits.stream().filter(h -> user.canRead(h)).toList();
    cache.put(req.question(), visible);
    return visible;
}
```
