The existing index already avoids a sort: Postgres walks one customer's entries backward by `created_at` and checks `status` on each row it fetches.

```
 Limit  (actual time=1.249..4.062 rows=10.00 loops=1)
   ->  Index Scan Backward using orders_customer_created_idx on orders  (actual time=1.249..4.059 rows=10.00 loops=1)
         Index Cond: (customer_id = 4242)
         Filter: (status = 'paid'::text)
         Rows Removed by Filter: 21
         Buffers: shared read=35
```

`Rows Removed by Filter: 21` means it fetched 31 rows from the table to keep 10: each of those is a page read. Fine for this customer, worse for a customer with hundreds of shipped orders and few paid ones.

Put both equality columns first and the sort column last:

```sql
CREATE INDEX orders_customer_status_created_idx ON orders (customer_id, status, created_at);
```

```
 Limit  (actual time=0.022..0.029 rows=10.00 loops=1)
   ->  Index Scan Backward using orders_customer_status_created_idx on orders  (actual time=0.022..0.028 rows=10.00 loops=1)
         Index Cond: ((customer_id = 4242) AND (status = 'paid'::text))
         Buffers: shared hit=10 read=3
```

Within one `(customer_id, status)` pair the entries are sorted by `created_at`, so Postgres jumps to the newest paid order and reads ten entries backward: 13 pages, no filter. `(status, customer_id, created_at)` works just as well for this query; `(customer_id, created_at, status)` doesn't, because `status` after the range column can't narrow the walk.

The cost: another index of roughly the size of the others (tens of MB here) that every insert, and every update of `status`, must maintain. Since it also serves every query the `(customer_id, created_at)` index serves *only when* a status is given, you can't simply drop the old one. Check `pg_stat_user_indexes` after a while and keep the indexes that earn their keep. Adding `INCLUDE (total_cents)` would make it an index-only scan, at the price of a wider index.
