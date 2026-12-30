```sql
BEGIN;
UPDATE emp SET manager_id = 200000 WHERE id = 1;
SET LOCAL statement_timeout = '3s';
\timing on

SAVEPOINT s;
WITH RECURSIVE chain AS (
    SELECT id, manager_id, 0 AS hops FROM emp WHERE id = 150000
    UNION ALL
    SELECT m.id, m.manager_id, c.hops + 1
    FROM emp m JOIN chain c ON m.id = c.manager_id
)
SELECT count(*) FROM chain;
ROLLBACK TO s;
```

```
ERROR:  canceling statement due to statement timeout
Time: 3003.135 ms (00:03.003)
```

The chain now goes 150000 → … → 2 → 1 → 200000 → 28572 → … → 2 → 1 → 200000 → … forever. Without the timeout, it would run until it ran out of memory or disk.

**Fix 1: `UNION`** discards rows identical to ones already produced. Since the rows here are `(id, manager_id)` pairs without a counter, the second lap produces only duplicates, and the recursion stops:

```sql
WITH RECURSIVE chain AS (
    SELECT id, manager_id FROM emp WHERE id = 150000
    UNION
    SELECT m.id, m.manager_id
    FROM emp m JOIN chain c ON m.id = c.manager_id
)
SELECT count(*) FROM chain;
```

```
 count 
-------
    14
```

Fourteen: the eight people from 150,000 up to the CEO, then 200,000 (the CEO's new manager) and the five managers above it (28572, 4082, 584, 84, 12), where the chain rejoins employee 2, already visited. Note that adding a `hops` column would break this fix: every row would be distinct.

**Fix 2: track the path** and refuse to visit an id twice:

```sql
WITH RECURSIVE chain AS (
    SELECT id, manager_id, ARRAY[id] AS path FROM emp WHERE id = 150000
    UNION ALL
    SELECT m.id, m.manager_id, c.path || m.id
    FROM emp m JOIN chain c ON m.id = c.manager_id
    WHERE m.id <> ALL (c.path)
)
SELECT count(*), max(cardinality(path)) FROM chain;
```

```
 count | max 
-------+-----
    14 |  14
```

**Fix 3: Postgres's `CYCLE` clause** (Postgres 14 and later) does the path tracking for you:

```sql
WITH RECURSIVE chain AS (
    SELECT id, manager_id FROM emp WHERE id = 150000
    UNION ALL
    SELECT m.id, m.manager_id
    FROM emp m JOIN chain c ON m.id = c.manager_id
) CYCLE id SET is_cycle USING path
SELECT count(*) FROM chain WHERE NOT is_cycle;
```

```
 count 
-------
    14
```

Finish with `ROLLBACK;`. A depth limit (`WHERE c.hops < 50`) is a fourth option, and a good safety net in addition to any of these. Better still, prevent cycles on write: check that the new manager isn't among the employee's own reports before updating.
