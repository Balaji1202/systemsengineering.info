```sql
SELECT c.name, count(*) AS orders, max(o.created_at) AS latest
FROM customers c
JOIN orders o ON o.customer_id = c.id
GROUP BY c.id
HAVING count(*) > 1
ORDER BY orders DESC;
```

```
    name     | orders |         latest
-------------+--------+------------------------
 Maya Chen   |      3 | 2026-05-03 12:15:00+00
 Sofia Rossi |      2 | 2026-04-02 18:25:00+00
(2 rows)
```

"More than one order" is a condition on a group, so it goes in `HAVING`; `WHERE count(*) > 1` is an error, because `WHERE` runs before any groups exist. An inner join is right here: customers with no orders can't have more than one.

If two customers could tie on the number of orders, add a tiebreaker such as `c.name` to `ORDER BY` to make the order stable.
