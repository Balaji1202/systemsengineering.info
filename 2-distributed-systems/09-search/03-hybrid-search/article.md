# Hybrid search

Keyword search and vector search fail in opposite ways. Keyword search finds `ECONNRESET` instantly and misses "the connection keeps dropping". Vector search understands the second and blurs the first into "some network error". Hybrid search runs both and merges the results, hoping to keep the strengths of each.

The merge is where it gets interesting. The two retrievers produce scores on unrelated scales: `ts_rank_cd` gave values like 0.4 and 2.2 in [Full-text search](info:full-text-search), and cosine distance runs from 0 to 2 with smaller meaning better. You can't add them. This article builds hybrid search in one SQL statement and then in Java, looks at what it costs, and shows why "hybrid" is not automatically better.

[Retrieval and reranking](https://balaji1202.github.io/aiengineering.info/retrieval-reranking.html) on aiengineering.info covers the retrieval-quality side: rank fusion as part of a retrieval-augmented app, and how to evaluate it. Here we stay with the database and the service around it.

## Reciprocal rank fusion

Reciprocal rank fusion (RRF) ignores scores and uses only positions. Each list gives every document it contains `1 / (k + rank)`, and a document's fused score is the sum over all lists:

```
score(d) = 1 / (60 + keyword_rank(d)) + 1 / (60 + semantic_rank(d))
```

A document missing from a list gets nothing from it. The constant `k` (60 is the usual value, from the paper that introduced RRF) flattens the curve, so rank 1 is not wildly more valuable than rank 5.

Work out a few scores:

| Keyword rank | Semantic rank | Score |
|---|---|---|
| 1 | none | 1/61 = 0.0164 |
| none | 1 | 1/61 = 0.0164 |
| 14 | 8 | 1/74 + 1/68 = 0.0282 |

A document that is 14th in one list and 8th in the other beats the top result of either list alone. That's the whole idea: agreement between two different kinds of evidence is a strong signal. It needs no calibration and no training, which is why RRF is the usual default.

## Hybrid search in one statement

We'll use the `items` table from [Vector indexes](info:vector-indexes) and give each row some text. The words are random, picked from a small support-ticket vocabulary like the `tickets` table in [Full-text search](info:full-text-search), so they have nothing to do with the vectors. That's unrealistic, and we'll see the effect:

```sql
SET maintenance_work_mem = '512MB';   -- adding the stored column below rebuilds the HNSW index
ALTER TABLE items ADD COLUMN body text;

UPDATE items SET body = array_to_string(ARRAY(
    SELECT w[1 + floor(random() * 50)::int]
    FROM generate_series(1, 25)
    WHERE items.id > 0), ' ')
FROM (SELECT ARRAY['order', 'late', 'refund', 'card', 'parcel', 'damaged', 'wrong', 'size', 'colour',
                   'delivery', 'courier', 'address', 'payment', 'declined', 'charged', 'twice', 'cancel',
                   'return', 'label', 'warehouse', 'gift', 'voucher', 'discount', 'code', 'account',
                   'password', 'email', 'invoice', 'tracking', 'missing', 'broken', 'lamp', 'table',
                   'chair', 'sofa', 'cushion', 'rug', 'mirror', 'shelf', 'desk', 'please', 'help',
                   'thanks', 'urgent', 'still', 'waiting', 'week', 'days', 'again', 'customer'] AS w) vocab;

ALTER TABLE items ADD COLUMN search tsvector
    GENERATED ALWAYS AS (to_tsvector('english', body)) STORED;
CREATE INDEX items_search_idx ON items USING gin (search);
VACUUM ANALYZE items;
```

The `UPDATE` rewrites every row, and the HNSW index is maintained along the way, so this takes a while (about a minute in a typical run). Adding the stored `search` column rewrites the table again and rebuilds every index on it; without the larger `maintenance_work_mem`, Postgres prints the `hnsw graph no longer fits` notice from [Vector indexes](info:vector-indexes) and the rebuild is slower. Now the search, for tenant 7. Each retriever is a CTE that numbers its top 40 rows; a `FULL OUTER JOIN` keeps documents found by either; the final `ORDER BY` applies the formula. In psql, `\gset` stores the query vector in a variable:

```sql
SET hnsw.ef_search = 100;
\set tenant 7
SELECT embedding AS qvec FROM queries WHERE id = 1 \gset

WITH keyword AS (
    SELECT id, row_number() OVER (ORDER BY ts_rank_cd(search, q) DESC, id) AS rank
    FROM items, to_tsquery('english', 'refund | lamp | damaged') AS q
    WHERE search @@ q AND tenant_id = :tenant
    ORDER BY rank
    LIMIT 40
),
semantic AS (
    SELECT id, row_number() OVER (ORDER BY embedding <=> :'qvec') AS rank
    FROM items
    WHERE tenant_id = :tenant
    ORDER BY embedding <=> :'qvec'
    LIMIT 40
)
SELECT coalesce(k.id, s.id) AS id,
       coalesce(1.0 / (60 + k.rank), 0) + coalesce(1.0 / (60 + s.rank), 0) AS score,
       k.rank AS keyword_rank, s.rank AS semantic_rank
FROM keyword k
FULL OUTER JOIN semantic s ON s.id = k.id
ORDER BY score DESC, id
LIMIT 10;
```

```
  id   |         score          | keyword_rank | semantic_rank
-------+------------------------+--------------+---------------
 12400 | 0.01639344262295081967 |            1 |
 32007 | 0.01639344262295081967 |              |             1
 16783 | 0.01612903225806451613 |            2 |
 39007 | 0.01612903225806451613 |              |             2
 10864 | 0.01587301587301587302 |            3 |
 82406 | 0.01587301587301587302 |              |             3
 15892 | 0.01562500000000000000 |            4 |
 41982 | 0.01562500000000000000 |              |             4
 37791 | 0.01538461538461538462 |            5 |
 50517 | 0.01538461538461538462 |              |             5
(10 rows)
```

The words are random, so your ids and the counts below will differ from these; the pattern won't. The two lists share no documents, so RRF simply interleaves them: keyword 1, semantic 1, keyword 2, semantic 2. That's what happens when the retrievers disagree completely, as ours must, since the text and the vectors are independent. On real data, where a document's words and its embedding describe the same thing, the documents that appear in both lists rise to the top as in the table above.

## Ties make results unstable

Notice the `, id` in both `ORDER BY` clauses. I added them after the first version of this query gave a different answer from the Java version below. Look at how the keyword scores are spread:

```sql
SELECT ts_rank_cd(search, to_tsquery('english', 'refund | lamp | damaged')) AS r, count(*)
FROM items
WHERE tenant_id = 7 AND search @@ to_tsquery('english', 'refund | lamp | damaged')
GROUP BY r ORDER BY r DESC LIMIT 5;
```

```
  r  | count
-----+-------
 0.7 |     2
 0.6 |     7
 0.5 |    61
 0.4 |   244
 0.3 |   638
```

The top 40 cuts through the 61 rows tied at 0.5. Without a tie-breaker, which of them make the list, and in which order, depends on the plan, the physical row order, and parallelism. Before I added the tie-breaker, one run had document 60116 at keyword rank 14 and semantic rank 8, putting it first with a score of 0.0282; with a different tie order it fell out of the keyword list and out of the top 10. Keyword scores tie often, especially on short texts. Always end the ranking with a unique column, so the same query gives the same answer.

## Where the time goes

`EXPLAIN ANALYZE` shows both retrievers inside one plan. If you still have the partial index `items_t7_hnsw` from [Vector indexes](info:vector-indexes), drop it first (`DROP INDEX items_t7_hnsw;`); with it, the semantic side uses that index and takes about 2 ms, which is the fix at work. Lines about buffers are removed and the 384-number vector is shortened to `[...]`:

```
 Limit (actual time=49.621..49.624 rows=10.00 loops=1)
   ->  Sort (actual time=49.621..49.623 rows=10.00 loops=1)
         ->  Hash Full Join (actual time=19.911..49.601 rows=80.00 loops=1)
               Hash Cond: (items.id = k.id)
               ->  Limit (actual time=3.611..33.266 rows=40.00 loops=1)
                     ->  WindowAgg (actual time=3.611..33.261 rows=40.00 loops=1)
                           ->  Index Scan using items_embedding_hnsw on items (actual time=3.608..33.236 rows=40.00 loops=1)
                                 Order By: (embedding <=> '[...]'::vector)
                                 Filter: (tenant_id = 7)
                                 Rows Removed by Filter: 977
               ->  Hash (actual time=16.295..16.296 rows=40.00 loops=1)
                     ->  Subquery Scan on k (actual time=16.287..16.292 rows=40.00 loops=1)
                           ->  Limit (actual time=16.286..16.290 rows=40.00 loops=1)
                                 ->  Sort (actual time=16.286..16.288 rows=40.00 loops=1)
                                       ->  WindowAgg (actual time=15.721..16.132 rows=3989.00 loops=1)
                                             ->  Sort (actual time=15.717..15.813 rows=3989.00 loops=1)
                                                   Sort Key: (ts_rank_cd(items_1.search, '''refund'' | ''lamp'' | ''damag'''::tsquery)) DESC, items_1.id
                                                   ->  Bitmap Heap Scan on items items_1 (actual time=6.787..14.941 rows=3989.00 loops=1)
                                                         Recheck Cond: ((tenant_id = 7) AND (search @@ '''refund'' | ''lamp'' | ''damag'''::tsquery))
                                                         ->  BitmapAnd (actual time=6.522..6.523 rows=0.00 loops=1)
                                                               ->  Bitmap Index Scan on items_tenant_idx (actual time=0.333..0.333 rows=5086.00 loops=1)
                                                               ->  Bitmap Index Scan on items_search_idx (actual time=6.066..6.066 rows=78715.00 loops=1)
 Execution Time: 49.732 ms
```

Read it from the bottom, as in [Query plans](info:query-plans). The keyword side combines two indexes with a `BitmapAnd`: the B-tree on `tenant_id` (5,086 rows) and the GIN index (78,715 rows), then ranks all 3,989 matches to keep 40. That took about 16 ms. The semantic side walks the HNSW graph, throwing away 977 rows of other tenants to collect 40 of tenant 7. That took about 33 ms. The join and final sort are almost free.

The two sides ran one after the other, so the total is roughly their sum: 49.7 ms here, and between 24 ms (warm) and 67 ms in my runs. One Postgres query runs on one backend process. If the two halves are this slow, run them in parallel from the application.

The semantic half also has the filtered-recall problem from [Vector indexes](info:vector-indexes): an HNSW walk with a selective tenant filter misses true neighbors. Use the same fixes here, a partial index or an exact path for small tenants.

## Hybrid search in Java

Two retrievers on two connections, run on virtual threads, then fused in the application. The `fuse` method takes a weight per list, which we'll use shortly:

```java
import java.sql.*;
import java.util.*;
import java.util.concurrent.*;

public class HybridSearch {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5433/search");

    static final String KEYWORD = """
            SELECT id FROM items
            WHERE tenant_id = ? AND search @@ to_tsquery('english', ?)
            ORDER BY ts_rank_cd(search, to_tsquery('english', ?)) DESC, id
            LIMIT 40""";
    static final String SEMANTIC = """
            SELECT id FROM items
            WHERE tenant_id = ?
            ORDER BY embedding <=> ?::vector
            LIMIT 40""";

    static Connection connect() throws SQLException {
        return DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"));
    }

    static List<Long> ids(PreparedStatement ps) throws SQLException {
        var ids = new ArrayList<Long>();
        try (var rs = ps.executeQuery()) {
            while (rs.next()) ids.add(rs.getLong(1));
        }
        return ids;
    }

    static List<Long> keyword(Connection c, int tenant, String query) throws SQLException {
        try (var ps = c.prepareStatement(KEYWORD)) {
            ps.setInt(1, tenant);
            ps.setString(2, query);
            ps.setString(3, query);
            return ids(ps);
        }
    }

    static List<Long> semantic(Connection c, int tenant, String vector) throws SQLException {
        try (var ps = c.prepareStatement(SEMANTIC)) {
            ps.setInt(1, tenant);
            ps.setString(2, vector);
            return ids(ps);
        }
    }

    // Reciprocal rank fusion: each list adds weight / (60 + rank) for every id it contains.
    static List<Long> fuse(List<Long> keyword, double keywordWeight, List<Long> semantic, double semanticWeight) {
        var score = new HashMap<Long, Double>();
        for (int r = 0; r < keyword.size(); r++) score.merge(keyword.get(r), keywordWeight / (60 + r + 1), Double::sum);
        for (int r = 0; r < semantic.size(); r++) score.merge(semantic.get(r), semanticWeight / (60 + r + 1), Double::sum);
        return score.entrySet().stream()
                .sorted(Map.Entry.<Long, Double>comparingByValue().reversed()
                        .thenComparing(Map.Entry.comparingByKey()))
                .limit(10).map(Map.Entry::getKey).toList();
    }

    public static void main(String[] args) throws Exception {
        int tenant = 7;
        String query = "refund | lamp | damaged";
        try (var k = connect(); var s = connect();
             var exec = Executors.newVirtualThreadPerTaskExecutor()) {
            s.createStatement().execute("SET hnsw.ef_search = 100");
            String vector;
            try (var rs = k.createStatement().executeQuery("SELECT embedding::text FROM queries WHERE id = 1")) {
                rs.next();
                vector = rs.getString(1);
            }
            for (int run = 1; run <= 3; run++) {
                long t0 = System.nanoTime();
                var sequential = fuse(keyword(k, tenant, query), 1.0, semantic(s, tenant, vector), 1.0);
                long t1 = System.nanoTime();
                Future<List<Long>> kf = exec.submit(() -> keyword(k, tenant, query));
                Future<List<Long>> sf = exec.submit(() -> semantic(s, tenant, vector));
                var parallel = fuse(kf.get(), 1.0, sf.get(), 1.0);
                long t2 = System.nanoTime();
                System.out.printf("run %d: sequential %.1f ms, parallel %.1f ms, same result: %b%n",
                        run, (t1 - t0) / 1e6, (t2 - t1) / 1e6, sequential.equals(parallel));
            }
            System.out.println("top 10: " + fuse(keyword(k, tenant, query), 1.0, semantic(s, tenant, vector), 1.0));
        }
    }
}
```

A JDBC connection can run only one statement at a time, so each retriever needs its own. In a service, both come from a [connection pool](https://balaji1202.github.io/java.info/connection-pool.html), and each search holds two connections for its duration; size the pool for that. The tenant comes in as a parameter, the same value in both queries.

```bash
java -cp "lib/*" HybridSearch.java
```

```
run 1: sequential 64.3 ms, parallel 21.7 ms, same result: true
run 2: sequential 37.4 ms, parallel 14.9 ms, same result: true
run 3: sequential 23.8 ms, parallel 27.3 ms, same result: true
top 10: [12400, 32007, 16783, 39007, 10864, 82406, 15892, 41982, 37791, 50517]
```

The fused list matches the SQL version, ties included. In parallel, latency is roughly the slower retriever instead of the sum, but with the noise you'd expect from three runs: run 3 was slower in parallel. Measure p50 and p99 over many queries before deciding, as in [Latency, throughput, and queueing](info:latency-throughput-queueing).

```warn header="Filters must be identical in both retrievers"
If the keyword query filters by tenant and permissions and the semantic query only by tenant, the fused result contains documents the user may not see, and it does so only for some queries, which makes the bug hard to find. Build the filter once, pass the same values to both, and test it with a user who is allowed to see almost nothing. [Retrieval access control](info:retrieval-access-control) covers this in depth.
```

## Hybrid is not automatically better

It is tempting to assume that two retrievers beat one. Here is one small evaluation, as an illustration rather than a benchmark (measure on your own data): 40 questions over 703 passages of the Python reference documentation, one small open embedding model, and an untuned keyword search (`ts_rank_cd` over an OR of stemmed words). Recall@5 is the share of questions whose right passage appeared in the top 5:

| Chunk size | Keyword | Vector | Hybrid (RRF) |
|---|---|---|---|
| 60 words | 58% | 72% | 75% |
| 120 words | 58% | 72% | 70% |
| 250 words | 60% | 80% | 72% |

Hybrid helped a little at 60 words, tied at 120, and lost 8 points at 250. The keyword retriever was weak, and RRF trusts both lists equally, so on many questions it pulled wrong passages up into a good vector list. With 40 questions, a few points is within noise; read this as a mechanism, not a ranking of methods.

Fusion helps when the retrievers are both reasonably good and fail on different queries. When that's not true, these are the levers, roughly in order:

1. **Fix the weak retriever.** Better analysis, the `simple` configuration for identifiers, or real BM25 do more than any fusion trick.
2. **Weight the lists.** `fuse(keyword, 0.5, semantic, 1.0)` halves the keyword list's influence. Choose weights on one set of questions and check them on another, or you will tune to your test set.
3. **Route by query.** A query that looks like an identifier (`ECONNRESET`, `PAY-402`, a quoted phrase, a SKU) can use keyword weight 1 and semantic weight 0.3; a long natural-language question the reverse.
4. **Retrieve wide, then rerank.** Use hybrid to build a candidate set of, say, 50, then let a slower, more accurate model order it. That's covered in [Retrieval and reranking](https://balaji1202.github.io/aiengineering.info/retrieval-reranking.html).
5. **Evaluate per query type.** An average over identifier questions and natural-language questions can hide a big win on one and a loss on the other.

## Keeping two indexes in step

Hybrid search has one more cost: two indexes that must agree. If a document has been updated in the text column but its embedding hasn't been recomputed yet, the two retrievers are searching different versions of it. If it was deleted from one store and not the other, it can still appear. When both live in the same Postgres row, as here, one transaction updates both and the problem disappears for deletes. The embedding still has to be computed outside the database, which is what [Ingestion pipelines](info:ingestion-pipelines) is about.

## Summary

- Keyword and vector scores are on different scales. Reciprocal rank fusion combines ranks instead: each list adds `1 / (60 + rank)`.
- Documents found by both retrievers rise to the top. When the lists don't overlap, RRF interleaves them.
- One SQL statement can do it with two CTEs, `row_number()`, and a `FULL OUTER JOIN`. The halves run one after the other: about 16 ms keyword plus 33 ms semantic here.
- Break ties with a unique column. Keyword scores tie often, and without a tie-breaker the same query can return different results.
- In Java, run the two retrievers on separate connections in parallel; latency becomes roughly the slower one, and each search holds two pooled connections.
- Apply exactly the same filters in both retrievers.
- Hybrid is not automatically better: in the source's 40-question test it ranged from 3 points better to 8 points worse than vector alone. Fix the weak retriever, weight or route, rerank, and evaluate per query type.
