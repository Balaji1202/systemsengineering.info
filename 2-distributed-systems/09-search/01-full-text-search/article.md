# Full-text search

A plain substring search, such as find-in-page or `LIKE '%refunds%'`, looks for exact characters. Type "refunds" and it finds "refunds", but not "refund" or "Refunded". A search box on a help center has to do better: it should match words, not characters, ignore "the" and "my", and put the most useful page first. That is keyword search, and it is still the best tool for error codes, product numbers, names, and any query where the exact word matters.

You don't need a search engine to get it. Postgres has full-text search built in, with an index type made for it. This article shows how it works, where it surprises people, and what it costs. Vector search, which matches meaning instead of words, comes next in [Vector indexes](info:vector-indexes), and [Hybrid search](info:hybrid-search) combines the two.

## A database for this chapter

The search chapter needs the `pgvector` extension later, so run a Postgres image that has it: the same Postgres 18 as `se-postgres` from [setup](info:setup), with one extension added, on port 5433 so it doesn't clash:

```bash
docker run -d --name se-pgvector \
  -e POSTGRES_PASSWORD="$PGPASSWORD" \
  -p 127.0.0.1:5433:5432 \
  -v se-pgvector-data:/var/lib/postgresql \
  pgvector/pgvector:pg18

docker exec -it se-pgvector psql -U postgres -c 'CREATE DATABASE search'
docker exec -it se-pgvector psql -U postgres -d search
```

Every example in this chapter runs in that `search` database. Start with eight help-center articles:

```sql
CREATE TABLE help_articles (
    id    int PRIMARY KEY,
    title text NOT NULL,
    body  text NOT NULL
);
INSERT INTO help_articles VALUES
(1, 'Refunds', 'Refunds are issued to the original card within 5 business days of the return arriving at our warehouse.'),
(2, 'Returning an item', 'You can return most items within 30 days. Print the prepaid label and drop the parcel at any post office.'),
(3, 'Gift cards', 'Gift cards never expire. A gift card cannot be refunded or exchanged for cash.'),
(4, 'Damaged deliveries', 'If an item arrives damaged, send us a photo within 7 days and we will ship a replacement or refund you.'),
(5, 'Payment declined', 'A declined card usually means the bank blocked the payment. Error code PAY-402 means insufficient funds.'),
(6, 'Shipping times', 'Standard shipping takes 3 to 5 business days. Express shipping arrives the next business day.'),
(7, 'Changing an order', 'Orders can be changed until they ship. After that, return the item and place a new order.'),
(8, 'Cancelling an order', 'Cancel an order from your account page. If the card was already charged, the refund takes 5 days.');
```

## Why LIKE is not enough

The first thing everyone tries is `ILIKE`:

```sql
SELECT id, title FROM help_articles WHERE body ILIKE '%refunds%';
```

```
 id |  title
----+---------
  1 | Refunds
(1 row)
```

Article 4 says "refund you", article 8 says "the refund takes 5 days", and article 3 says "refunded". All three are about refunds, and `ILIKE` misses them because the characters differ. It also can't rank: every row either matches or doesn't. And on a big table it reads every row, as you'll measure below.

## Documents and queries

Full-text search turns text into a `tsvector`: a sorted list of normalized words, called lexemes, with their positions.

```sql
SELECT to_tsvector('english', 'Refunds are issued to the original card within 5 business days.');
```

```
'5':9 'busi':10 'card':7 'day':11 'issu':3 'origin':6 'refund':1 'within':8
```

Three things happened. Words were lowercased. Stop words such as "are", "to", and "the" were dropped, because they appear everywhere and say nothing. And words were stemmed: "Refunds" became `refund`, "issued" became `issu`. Stems needn't be readable; they only have to be the same for "refund", "refunds", and "refunded".

The `'english'` argument is the text-search configuration: which stop-word list and which stemmer to use. Postgres ships with configurations for many languages plus `simple`, which lowercases and does nothing else.

A query becomes a `tsquery`, and `@@` asks whether a document matches it:

```sql
SELECT id, title
FROM help_articles
WHERE to_tsvector('english', title || ' ' || body) @@ to_tsquery('english', 'refund | card');
```

```
 id |        title
----+---------------------
  1 | Refunds
  3 | Gift cards
  4 | Damaged deliveries
  5 | Payment declined
  8 | Cancelling an order
(5 rows)
```

In `to_tsquery`, `|` means OR, `&` means AND, `!` means NOT, and `<->` means "followed by". The query is stemmed with the same configuration as the documents, so "refunded" in article 3 now matches.

## The AND trap

Users don't type `refund | card`. They type questions. Postgres has two functions that turn free text into a `tsquery`, and both join the words with AND:

```sql
SELECT plainto_tsquery('english', 'how long do refunds take to reach my card');
```

```
                plainto_tsquery
-----------------------------------------------
 'long' & 'refund' & 'take' & 'reach' & 'card'
```

Every word must appear in the same document. No article contains "long", "reach", "refund", "take", and "card", so the query returns nothing:

```sql
SELECT id, title FROM help_articles
WHERE to_tsvector('english', title || ' ' || body)
      @@ plainto_tsquery('english', 'how long do refunds take to reach my card');
```

```
 id | title
----+-------
(0 rows)
```

This is the most common way keyword search fails in practice: the longer and more natural the question, the more likely one word is missing. `websearch_to_tsquery` has the same AND default but also understands quotes, `-`, and `or`, which suits a power-user search box:

```sql
SELECT websearch_to_tsquery('english', '"gift card" -expired or voucher');
```

```
           websearch_to_tsquery
------------------------------------------
 'gift' <-> 'card' & !'expir' | 'voucher'
```

For question-style input, build an OR query from the question's own lexemes and let ranking sort the results. The first task at the end of this article does exactly that.

## Ranking

A match is a yes or no. Ranking decides the order. Postgres has two functions, `ts_rank` (based on how often the query words appear) and `ts_rank_cd` (which also rewards query words appearing close together). Both can use weights: a word in the title should count more than one in the body.

Store the weighted `tsvector` in a generated column, so it is computed once on write instead of on every query:

```sql
ALTER TABLE help_articles ADD COLUMN search tsvector GENERATED ALWAYS AS (
    setweight(to_tsvector('english', title), 'A') ||
    setweight(to_tsvector('english', body),  'B')
) STORED;

SELECT id, title,
       round(ts_rank(search, q)::numeric, 3)    AS rank,
       round(ts_rank_cd(search, q)::numeric, 3) AS rank_cd
FROM help_articles, to_tsquery('english', 'refund | card') q
WHERE search @@ q
ORDER BY rank DESC;
```

```
 id |        title        | rank  | rank_cd
----+---------------------+-------+---------
  3 | Gift cards          | 0.469 |   2.200
  1 | Refunds             | 0.456 |   1.800
  8 | Cancelling an order | 0.243 |   0.800
  4 | Damaged deliveries  | 0.122 |   0.400
  5 | Payment declined    | 0.122 |   0.400
(5 rows)
```

"Gift cards" beats "Refunds" for a refund question: it mentions "card" three times (once in the title) and "refunded" once, while the Refunds article mentions "refund" twice and "card" once. Both functions just count.

A real search engine would notice that "card" appears in four of the eight articles while "refund" is more specific, and give the rarer word more weight. That idea is called inverse document frequency (IDF), and it is at the heart of BM25, the standard scoring function in Elasticsearch, OpenSearch, and Lucene. **`ts_rank` and `ts_rank_cd` do not use IDF.** They look at one document at a time and never at the collection.

```smart header="When you need BM25"
For a small help center, weights and `ts_rank_cd` are usually good enough. When ranking quality matters, there are three ways to get BM25: an extension such as ParadeDB's `pg_search`, which adds a BM25 index to Postgres; a search engine (Elasticsearch, OpenSearch, Meilisearch, Typesense) fed from your database; or combining keyword and vector results with [rank fusion](info:hybrid-search), which needs only the order, not the scores. [Retrieval and reranking](https://balaji1202.github.io/aiengineering.info/retrieval-reranking.html) on aiengineering.info covers the scoring side and how to measure it.
```

To show users why a result matched, `ts_headline` marks the matching words:

```sql
SELECT ts_headline('english', body, to_tsquery('english', 'refund & card'),
                   'StartSel=[, StopSel=]')
FROM help_articles WHERE id = 8;
```

```
 from your account page. If the [card] was already charged, the [refund] takes 5 days.
```

## Identifiers and the simple configuration

Stemming is good for prose and bad for identifiers. Compare the two configurations on a log line:

```sql
SELECT to_tsvector('english', 'order-service ECONNRESET in v2.3.1'),
       to_tsvector('simple',  'order-service ECONNRESET in v2.3.1');
```

```
                           to_tsvector                           |                               to_tsvector
-----------------------------------------------------------------+--------------------------------------------------------------------------
 'econnreset':4 'order':2 'order-servic':1 'servic':3 'v2.3.1':6 | 'econnreset':4 'in':5 'order':2 'order-service':1 'service':3 'v2.3.1':6
```

The English stemmer turned the service name into `order-servic`. Searches still work, since the query goes through the same stemmer, but anything that compares lexemes outside Postgres (highlighting in the app, a synonym list, a report of popular search terms) sees a word nobody typed. The `simple` configuration keeps identifiers intact.

A common setup for logs, tickets, and code is two generated columns: an `english` one for the prose and a `simple` one for identifiers, searched together with OR. Error codes, SKUs, UUIDs, and function names are where keyword search beats embeddings most clearly, so it pays to keep them exact.

## The GIN index

Without an index, `@@` has to compute or read the `tsvector` of every row. The index that makes it fast is GIN, a generalized inverted index: for every lexeme, the list of rows that contain it, like the index at the back of a book.

![An inverted index maps each lexeme to the rows containing it; the query intersects or unions those lists](full-text-search-inverted-index.svg)

A query for `refund & card` fetches two lists and intersects them. It never looks at a row that has neither word.

To feel the difference, generate a million support tickets. Each gets 25 random words from a 50-word vocabulary, and every thousandth ticket also mentions `ECONNRESET`:

```sql
CREATE TABLE tickets (id bigint PRIMARY KEY, body text NOT NULL);

SELECT setseed(0.42);
INSERT INTO tickets
SELECT g,
       array_to_string(ARRAY(
           SELECT w[1 + floor(random() * array_length(w, 1))::int]
           FROM generate_series(1, 25)
           WHERE g > 0                       -- makes Postgres re-run this for every row
       ), ' ')
       || CASE WHEN g % 1000 = 0 THEN ' checkout failed with ECONNRESET' ELSE '' END
FROM generate_series(1, 1000000) g,
     (SELECT ARRAY['order', 'late', 'refund', 'card', 'parcel', 'damaged', 'wrong', 'size', 'colour',
                   'delivery', 'courier', 'address', 'payment', 'declined', 'charged', 'twice', 'cancel',
                   'return', 'label', 'warehouse', 'gift', 'voucher', 'discount', 'code', 'account',
                   'password', 'email', 'invoice', 'tracking', 'missing', 'broken', 'lamp', 'table',
                   'chair', 'sofa', 'cushion', 'rug', 'mirror', 'shelf', 'desk', 'please', 'help',
                   'thanks', 'urgent', 'still', 'waiting', 'week', 'days', 'again', 'customer'] AS w) vocab;
VACUUM ANALYZE tickets;
```

The table is 206 MB. Searching it with `ILIKE` reads all of it (timings in this article are from a typical run on a laptop):

```sql
EXPLAIN ANALYZE SELECT id FROM tickets WHERE body ILIKE '%econnreset%';
```

```
 Gather (actual time=1.197..349.926 rows=1000.00 loops=1)
   Workers Planned: 2
   Workers Launched: 2
   ->  Parallel Seq Scan on tickets (actual time=1.255..348.290 rows=333.33 loops=3)
         Filter: (body ~~* '%econnreset%'::text)
         Rows Removed by Filter: 333000
 Execution Time: 349.952 ms
```

Now add a stored `tsvector` and a GIN index on it:

```sql
ALTER TABLE tickets ADD COLUMN search tsvector
    GENERATED ALWAYS AS (to_tsvector('english', body)) STORED;
CREATE INDEX tickets_search_idx ON tickets USING gin (search);

EXPLAIN ANALYZE SELECT id FROM tickets WHERE search @@ to_tsquery('english', 'econnreset');
```

```
 Bitmap Heap Scan on tickets (actual time=0.109..0.303 rows=1000.00 loops=1)
   Recheck Cond: (search @@ '''econnreset'''::tsquery)
   Heap Blocks: exact=1000
   ->  Bitmap Index Scan on tickets_search_idx (actual time=0.054..0.054 rows=1000.00 loops=1)
         Index Cond: (search @@ '''econnreset'''::tsquery)
 Execution Time: 0.322 ms
```

From 350 ms to 0.3 ms. The first run after building the index took 3.2 ms, because the 1,000 matching table pages were not yet in memory. The plan shape, a bitmap index scan feeding a bitmap heap scan, is explained in [Query plans](info:query-plans).

## What it costs

The speed is paid for on the write side, and in disk:

| | Size or time |
|---|---|
| Table without the `search` column | 206 MB |
| Table with the stored `tsvector` | 490 MB |
| `ALTER TABLE ... ADD COLUMN ... STORED` | 10.1 s, rewrites the table |
| GIN index | 23 MB, built in 1.1 s |

The stored `tsvector` more than doubled the table, because it repeats every word with its positions. You could skip the column and build an expression index on `to_tsvector('english', body)` instead. That saves the space, but every query must repeat the exact expression to use the index, and ranking has to recompute the vector for every matching row.

The `ALTER TABLE` rewrote all million rows while holding a lock that blocks reads and writes. On a live table, add a plain nullable column, backfill it in batches, and build the index with `CREATE INDEX CONCURRENTLY`, as described in [Locks and deadlocks](info:locks-deadlocks).

GIN indexes are also slower to update than B-trees, because one new row touches one entry per distinct lexeme. Postgres softens this with a pending list: new entries go into an unsorted list first and are merged in bulk by VACUUM or when the list fills. That keeps inserts fast, but searches must also scan the pending list, so a table with heavy inserts and no autovacuum can see search latency creep up.

## Common words are slow

Rare words make short lists. Common words make long ones:

```sql
EXPLAIN ANALYZE
SELECT id FROM tickets
WHERE search @@ to_tsquery('english', 'refund & damaged & lamp')
ORDER BY ts_rank(search, to_tsquery('english', 'refund & damaged & lamp')) DESC
LIMIT 10;
```

```
 Limit  (cost=730.87..730.88 rows=1 width=12) (actual time=63.345..63.346 rows=10.00 loops=1)
   ->  Sort  (cost=730.87..730.88 rows=1 width=12) (actual time=63.344..63.345 rows=10.00 loops=1)
         Sort Key: (ts_rank(search, '''refund'' & ''damag'' & ''lamp'''::tsquery)) DESC
         Sort Method: top-N heapsort  Memory: 25kB
         ->  Bitmap Heap Scan on tickets  (cost=726.85..730.86 rows=1 width=12) (actual time=22.269..61.698 rows=57915.00 loops=1)
               Recheck Cond: (search @@ '''refund'' & ''damag'' & ''lamp'''::tsquery)
               Heap Blocks: exact=38479
               ->  Bitmap Index Scan on tickets_search_idx  (cost=0.00..726.85 rows=1 width=0) (actual time=19.611..19.611 rows=57915.00 loops=1)
 Execution Time: 63.357 ms
```

Two lessons are in this plan. First, the user wanted 10 results, but Postgres had to fetch all 57,915 matches and rank each one before picking the top 10: ranking cost grows with the number of matches, not with `LIMIT`. Second, the planner guessed 1 row and got 57,915, because it has no statistics on word combinations ([Query plans](info:query-plans)). Here the plan was still fine; in a join, a guess that wrong can choose a bad strategy.

This vocabulary is tiny, so every word is common. Real text is kinder, but the pattern holds: a query made of popular words is the slowest query your search box will get. Stop words, a cap on the number of candidates you rank, or a search engine with a proper top-k algorithm are the fixes.

## Typos and substrings with pg_trgm

Full-text search matches whole words. It can't match "ordr" to "order" or find "connres" inside "ECONNRESET". The `pg_trgm` extension handles both by splitting text into three-letter pieces:

```sql
CREATE EXTENSION pg_trgm;
SELECT show_trgm('refund');
```

```
{"  r"," re",efu,fun,"nd ",ref,und}
```

Two strings are similar if they share many trigrams. That gives typo-tolerant matching:

```sql
SELECT title, round(similarity(title, 'cancelling an ordr')::numeric, 2)
FROM help_articles ORDER BY 2 DESC LIMIT 3;
```

```
        title        | round
---------------------+-------
 Cancelling an order |  0.77
 Changing an order   |  0.32
 Returning an item   |  0.16
```

And `title % 'refnds'` (true when similarity is above 0.3 by default) finds "Refunds". A GIN index with the `gin_trgm_ops` operator class also speeds up `LIKE` and `ILIKE` with a leading wildcard, which no B-tree can do:

```sql
CREATE INDEX tickets_body_trgm ON tickets USING gin (body gin_trgm_ops);
```

After this, `body ILIKE '%econnreset%'` dropped from 350 ms to 2.4 ms. The cost is real, though: the trigram index was 139 MB and took 9.2 seconds to build, six times bigger than the full-text index. Use it on short columns such as titles, names, and SKUs, where typo tolerance or substring search is worth it, rather than on every body column.

## When to reach for something else

Postgres full-text search is a good default when the data already lives in Postgres, the corpus is up to a few million documents, and you want search results to be transactionally consistent with the rows. It gets uncomfortable when:

- Ranking quality matters and you need BM25, synonyms, per-field analyzers, or typo tolerance everywhere.
- The corpus is large enough that search load competes with transactional load on the primary. A [read replica](info:replication) helps for a while.
- You need facets, aggregations, and "did you mean" across many fields.

Then a dedicated engine (Elasticsearch, OpenSearch, Meilisearch, Typesense) fed by an [ingestion pipeline](info:ingestion-pipelines) is the usual answer, at the cost of running another system and keeping it in sync.

## Summary

- `ILIKE` matches characters, can't rank, and scans the whole table. Full-text search matches normalized words.
- `to_tsvector` lowercases, drops stop words, and stems. `to_tsquery` supports `&`, `|`, `!`, and `<->`. Both must use the same configuration.
- `plainto_tsquery` and `websearch_to_tsquery` join words with AND, so long questions often return nothing. Build an OR query from the question's lexemes and rank the results.
- `ts_rank` and `ts_rank_cd` count matches; they don't know how rare a word is. For BM25, use an extension, a search engine, or rank fusion.
- Use the `simple` configuration for identifiers such as error codes, service names, and versions.
- A GIN index on a stored `tsvector` took a search from 350 ms to 0.3 ms on a million rows, at the cost of a table that more than doubled and slower writes.
- Ranking cost grows with the number of matches, not with `LIMIT`. Common words are the slowest queries.
- `pg_trgm` adds typo tolerance and fast `%substring%` matching, with a much bigger index.
