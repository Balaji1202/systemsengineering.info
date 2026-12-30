importance: 5

---

# Prune or scatter?

Using the two tables from the article, predict which partitions each query touches, then check with `EXPLAIN`:

1. `SELECT * FROM ev_h WHERE user_id IN (4242, 17)`
2. `SELECT * FROM ev_r WHERE created_at >= now() - interval '7 days'`
3. `SELECT * FROM ev_r WHERE user_id = 4242 AND created_at >= '2026-03-15' AND created_at < '2026-03-20'`
4. `SELECT * FROM ev_h WHERE user_id + 0 = 4242`
