importance: 4

---

# Search for a service name

An on-call engineer searches the logs for the service `order-service`. The `logs` table has a stemmed column and an unstemmed one:

```sql
CREATE TABLE logs (id int PRIMARY KEY, line text NOT NULL);
INSERT INTO logs VALUES
(1, 'order-service timed out calling payments'),
(2, 'orders service dashboard is slow'),
(3, 'ordering-service restarted'),
(4, 'servicing the order queue took 3s');
ALTER TABLE logs
  ADD COLUMN words  tsvector GENERATED ALWAYS AS (to_tsvector('english', line)) STORED,
  ADD COLUMN tokens tsvector GENERATED ALWAYS AS (to_tsvector('simple',  line)) STORED;
```

The search box builds `to_tsquery('english', 'order & service')` and returns all four lines. Explain why each line matched, then write a query that returns only line 1.
