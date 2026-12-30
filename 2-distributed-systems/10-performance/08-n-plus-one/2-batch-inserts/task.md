importance: 4

---

# Batch the inserts

Create a table `order_events (id bigserial PRIMARY KEY, order_id bigint NOT NULL, kind text NOT NULL)` and insert 1,000 rows three ways, in one transaction each:

1. one `executeUpdate()` per row,
2. JDBC batching with `addBatch()` and one `executeBatch()`,
3. one statement that inserts all rows.

Time each directly against Postgres, then through the `DelayProxy` from the article with a 1 ms delay. Explain the difference.
