Let `to_tsvector` do the normalizing, then join the lexemes with `|`:

```sql
WITH q AS (
    SELECT to_tsquery('english',
             array_to_string(
               tsvector_to_array(to_tsvector('english', 'how long do refunds take to reach my card')),
               ' | ')) AS q
)
SELECT id, title, round(ts_rank_cd(search, q)::numeric, 2) AS rank
FROM help_articles, q
WHERE search @@ q
ORDER BY rank DESC, id;
```

The inner part produces `card | long | reach | refund | take`, and the query returns:

```
 id |        title        | rank
----+---------------------+------
  3 | Gift cards          | 2.20
  1 | Refunds             | 1.80
  8 | Cancelling an order | 1.20
  4 | Damaged deliveries  | 0.40
  5 | Payment declined    | 0.40
  6 | Shipping times      | 0.40
(6 rows)
```

Six results instead of zero. The order still isn't ideal: "Gift cards" is first because it mentions "card" most often, and `ts_rank_cd` doesn't know that "card" is a common word here. That's the missing IDF from the article, and the reason hybrid search and rerankers exist.

In application code, pass the question as a parameter (`to_tsvector('english', ?)`), never by building the SQL string.

For a question made only of stop words, `to_tsvector` returns an empty vector, the array is empty, and `to_tsquery('english', '')` returns an empty query with a notice:

```
NOTICE:  text-search query doesn't contain lexemes: ""
```

An empty query matches nothing, so the result is zero rows, not an error. Your application should still notice this case and show a helpful message rather than "no results".
