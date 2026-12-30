In a typical run the statistics are:

```
         most_common_vals         |           most_common_freqs            | n_distinct
----------------------------------+----------------------------------------+------------
 {shipped,paid,cancelled,pending} | {0.60496664,0.3446,0.0299,0.020533333} |          4

 reltuples
-----------
     5e+06
```

`ANALYZE` read a random sample of the table (30,000 rows with the default statistics target) and found these four values with these frequencies. For `status = 'pending'`, the estimate is the frequency times the row count: 0.020533 × 5,000,000 ≈ 102,667.

```
 Gather  (cost=1000.00..78975.37 rows=102667 width=35)
```

The true count is 99,604, so the estimate is 3% high: as good as estimates get, because it comes from a sample.

`'refunded'` doesn't appear in the sample, and the four common values already account for 100% of it, so the planner assumes almost no rows match and clamps the estimate to its minimum:

```
 Gather  (cost=1000.00..68708.77 rows=1 width=35)
```

Here that's correct: there are no refunded orders. It becomes a problem when a rare value suddenly isn't rare, for example after a batch job marks 200,000 orders `refunded`. Until the next `ANALYZE`, any query filtering on `'refunded'` is planned for one row, and a nested loop that's perfect for one row can run for minutes against 200,000. Run `ANALYZE orders` after such a job, or at least know that autovacuum's next analysis is what fixes it.

For columns with many distinct values, the planner also uses a histogram of the remaining values; `ALTER TABLE orders ALTER COLUMN status SET STATISTICS 1000` makes it keep more values and sample more rows.
