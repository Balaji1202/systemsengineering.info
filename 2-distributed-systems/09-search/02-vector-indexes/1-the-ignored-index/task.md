importance: 5

---

# The ignored index

A teammate created a table of 4,946 document vectors and an HNSW index:

```sql
CREATE INDEX docs_embedding_idx ON docs USING hnsw (embedding vector_l2_ops);
```

The search code runs:

```sql
SELECT id FROM docs ORDER BY embedding <=> $1 LIMIT 10;
```

It is fast enough today, but they expect the table to grow to a few million rows. Will the index help when it does? Check with `EXPLAIN ANALYZE`, explain what you see, and give two ways to fix it.
