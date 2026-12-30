importance: 5

---

# The ignored index

A teammate created a table of about 5,000 document vectors and an HNSW index. To reproduce it, copy one tenant's rows from the article's `items` table:

```sql
CREATE TABLE docs AS SELECT id, embedding FROM items WHERE tenant_id = 3;
CREATE INDEX docs_embedding_idx ON docs USING hnsw (embedding vector_l2_ops);
```

The search code runs:

```sql
SELECT id FROM docs ORDER BY embedding <=> $1 LIMIT 10;
```

`$1` is the query vector the application passes in. In psql, use one of the test queries in its place: `(SELECT embedding FROM queries WHERE id = 1)`.

It is fast enough today, but they expect the table to grow to a few million rows. Will the index help when it does? Check with `EXPLAIN ANALYZE`, explain what you see, and give two ways to fix it.
