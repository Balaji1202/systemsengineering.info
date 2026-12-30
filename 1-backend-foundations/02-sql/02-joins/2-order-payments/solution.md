```sql
SELECT o.id, c.name, o.status, p.amount, p.status AS payment
FROM orders o
JOIN customers c     ON c.id = o.customer_id
LEFT JOIN payments p ON p.order_id = o.id AND p.status = 'captured'
ORDER BY o.id;
```

```
 id |    name     |  status   | amount | payment
----+-------------+-----------+--------+----------
  1 | Maya Chen   | shipped   | 318.00 | captured
  2 | Maya Chen   | paid      |  79.00 | captured
  3 | Ravi Kumar  | shipped   | 349.00 | captured
  4 | Sofia Rossi | shipped   | 420.00 | captured
  5 | Sofia Rossi | refunded  | (null) | (null)
  6 | Tom Becker  | pending   | (null) | (null)
  7 | Aisha Bello | paid      | 222.50 | captured
  8 | Emma Wilson | cancelled | (null) | (null)
  9 | Kenji Sato  | shipped   |  50.00 | captured
 10 | Maya Chen   | shipped   | 609.00 | captured
(10 rows)
```

Two decisions make this work:

- **Customers use an inner join, payments a left join.** Every order has a customer (`customer_id` is `NOT NULL` with a foreign key), so an inner join loses nothing. Not every order has a payment, so that side must be a left join.
- **`p.status = 'captured'` is in `ON`.** It decides which payments match. Order 4's failed payment doesn't match, so order 4 appears once. Orders 5, 6, and 8 have no captured payment and keep their row with `NULL`s. Had the condition been in `WHERE`, those three orders would have vanished, because `NULL = 'captured'` isn't true.

This query assumes an order has at most one captured payment. If the business allowed split payments, an order could still appear twice, and you'd sum the payments per order first. [Aggregation](info:aggregation) shows how.
