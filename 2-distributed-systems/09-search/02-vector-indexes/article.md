# Vector indexes

An embedding model turns a piece of text into a list of numbers, a vector, so that texts with similar meaning get vectors that point in similar directions. "How do I get my money back?" and "Refund policy" share no words, but their vectors are close. [Embeddings](https://balaji1202.github.io/aiengineering.info/embeddings.html) and [Vector search](https://balaji1202.github.io/aiengineering.info/vector-search.html) on aiengineering.info explain where the vectors come from and how to use them in a retrieval app. This article is about the database side: how Postgres finds the nearest vectors among a hundred thousand, how fast, how accurately, and what breaks when you add a `WHERE` clause.

A normal index, as in [Indexes](info:indexes), trades disk space and write speed for fast reads, and always returns the right answer. Vector indexes make one more trade: they are approximate. They return almost the nearest neighbors, and you choose how close "almost" is.

## Test data without a model

Use the `se-pgvector` container and `search` database from [Full-text search](info:full-text-search). Enable the extension:

```sql
CREATE EXTENSION vector;
```

A `vector(384)` column holds 384 numbers, the size many small embedding models produce. You don't need a model to test the database: random vectors with some structure behave the same way for indexing. The script makes 1,000 random "topic" centers with 100 noisy points around each, normalized to length 1 like real embeddings, and gives each row a random tenant from 1 to 20 for filtering later. The 200 test queries are new noisy points around some of the centers:

```sql
SELECT setseed(0.42);
CREATE TABLE centers AS
SELECT c AS id, array_agg(random_normal()::real) AS v
FROM generate_series(1, 1000) c, generate_series(1, 384) d
GROUP BY c;

CREATE TABLE items (
    id        bigint PRIMARY KEY,
    tenant_id int    NOT NULL,
    embedding vector(384) NOT NULL
);
INSERT INTO items
SELECT i, 1 + floor(random() * 20)::int,
       l2_normalize(ARRAY(SELECT c.v[d] + 1.5 * random_normal() FROM generate_series(1, 384) d)::vector)
FROM generate_series(1, 100000) i
JOIN centers c ON c.id = 1 + i % 1000;

CREATE TABLE queries AS
SELECT q AS id,
       l2_normalize(ARRAY(SELECT c.v[d] + 1.5 * random_normal() FROM generate_series(1, 384) d)::vector)::vector(384) AS embedding
FROM generate_series(1, 200) q
JOIN centers c ON c.id = 1 + (q * 7) % 1000;

VACUUM ANALYZE items;
```

The `items` table is 156 MB: each vector is 384 four-byte floats, about 1.5 kB.

```warn header="Synthetic data flatters some indexes"
Real embeddings are less neatly clustered. With an earlier version of this data (200 tight clusters), IVFFlat found 100% of the true neighbors at its cheapest setting, which it never does on real text. Use synthetic data to learn the knobs, then measure on your own embeddings before choosing settings.
```

## Exact search

The query for "the 10 nearest items" is an `ORDER BY` on a distance operator:

```sql
SELECT id FROM items
ORDER BY embedding <=> (SELECT embedding FROM queries WHERE id = 1)
LIMIT 10;
```

pgvector has several distance operators: `<->` for Euclidean distance, `<=>` for cosine distance, and `<#>` for negative inner product. For vectors of length 1 they all give the same order. Use the one your embedding model's documentation recommends, and the same one in the index.

Without an index, Postgres computes the distance to all 100,000 rows and keeps the 10 smallest. That is exact: by definition it finds the true nearest neighbors. Its cost grows linearly with the table.

To measure it, and everything that follows, here is a small benchmark. It runs the 200 queries, records their latency, and computes recall@10: the share of the true 10 nearest neighbors the search returned. It needs only the PostgreSQL driver from [SQL from Java](info:sql-from-java):

```java
import java.sql.*;
import java.util.*;

// Usage: java VectorBench.java exact
//        java VectorBench.java hnsw.ef_search 10 40 100 200
//        java VectorBench.java ivfflat.probes 1 5 20
// Add -Dtenant=7 before the file name to search only one tenant's rows.
public class VectorBench {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5433/search");

    static final String TENANT = System.getProperty("tenant");
    static final String SEARCH = "SELECT id FROM items "
            + (TENANT == null ? "" : "WHERE tenant_id = " + Integer.parseInt(TENANT) + " ")
            + "ORDER BY embedding <=> ?::vector LIMIT 10";

    record Run(double p50, double p95, double recall, double avgResults) {}

    static List<List<Long>> search(Connection c, List<String> queries, double[] millis) throws SQLException {
        var results = new ArrayList<List<Long>>();
        try (var ps = c.prepareStatement(SEARCH)) {
            for (int i = 0; i < queries.size(); i++) {
                long start = System.nanoTime();
                ps.setString(1, queries.get(i));
                var ids = new ArrayList<Long>();
                try (var rs = ps.executeQuery()) {
                    while (rs.next()) ids.add(rs.getLong(1));
                }
                millis[i] = (System.nanoTime() - start) / 1e6;
                results.add(ids);
            }
        }
        return results;
    }

    static Run measure(Connection c, List<String> queries, List<List<Long>> exact) throws SQLException {
        search(c, queries, new double[queries.size()]);             // warm-up pass
        double[] millis = new double[queries.size()];
        var found = search(c, queries, millis);
        Arrays.sort(millis);
        double hits = 0, results = 0;
        for (int i = 0; i < queries.size(); i++) {
            var truth = new HashSet<>(exact.get(i));
            hits += found.get(i).stream().filter(truth::contains).count() / 10.0;
            results += found.get(i).size();
        }
        int n = queries.size();
        return new Run(millis[n / 2], millis[(int) (n * 0.95)], hits / n, results / n);
    }

    public static void main(String[] args) throws SQLException {
        try (var c = DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD")); var st = c.createStatement()) {
            var queries = new ArrayList<String>();
            try (var rs = st.executeQuery("SELECT embedding::text FROM queries ORDER BY id")) {
                while (rs.next()) queries.add(rs.getString(1));
            }
            st.execute("SET enable_indexscan = off");                // force the exact answer
            var exact = search(c, queries, new double[queries.size()]);
            if (args[0].equals("exact")) {
                print("exact scan", measure(c, queries, exact));
                return;
            }
            st.execute("RESET enable_indexscan");
            for (int i = 1; i < args.length; i++) {
                st.execute("SET " + args[0] + " = " + Integer.parseInt(args[i]));
                print(args[0] + "=" + args[i], measure(c, queries, exact));
            }
        }
    }

    static void print(String label, Run r) {
        System.out.printf("%-20s p50 %6.2f ms  p95 %6.2f ms  recall@10 %5.1f%%  results %.1f%n",
                label, r.p50(), r.p95(), r.recall() * 100, r.avgResults());
    }
}
```

`SET enable_indexscan = off` gives the exact answer: the planner can't use a vector index, so it scans every row. The last column, the average number of results, looks pointless now. It won't later.

```bash
java -cp "lib/*" VectorBench.java exact
```

```
exact scan           p50  35.33 ms  p95  36.75 ms  recall@10 100.0%  results 10.0
```

Timings are from a typical run on a laptop; across runs the exact scan's p50 was 22 to 35 ms. Fine for a few queries a second on 100,000 rows; at ten million rows it would be a hundred times slower.

## HNSW

HNSW (hierarchical navigable small world) builds a graph in which each vector is linked to some of its near neighbors. The graph has layers: the top layer has a few nodes with long links, and each layer below has more nodes and shorter links. A search enters at the top, greedily moves to whichever neighbor is closer to the query, drops a layer when it can't get closer, and finishes in the bottom layer, which contains every row.

![HNSW walks a layered graph toward the query; IVFFlat searches only the nearest clusters](vector-indexes-hnsw-ivfflat.svg)

```sql
SET maintenance_work_mem = '512MB';
CREATE INDEX items_embedding_hnsw ON items USING hnsw (embedding vector_cosine_ops);
```

The operator class `vector_cosine_ops` must match the operator in your queries (`<=>`). An index built with `vector_l2_ops` is simply not used by an `ORDER BY embedding <=> ...`, and nothing warns you; the query quietly falls back to the exact scan.

The build took 20.4 seconds and produced a 195 MB index, bigger than the 156 MB table. Two build parameters control the graph: `m`, the number of links per node (default 16), and `ef_construction`, how many candidates the build considers for each node (default 64). One query parameter matters most: `hnsw.ef_search`, how many candidates the search keeps while walking (default 40). A bigger list means more of the graph explored, higher recall, and more time:

```bash
java -cp "lib/*" VectorBench.java hnsw.ef_search 10 40 100 200
```

```
hnsw.ef_search=10    p50   0.44 ms  p95   0.63 ms  recall@10  66.6%  results 10.0
hnsw.ef_search=40    p50   0.76 ms  p95   1.07 ms  recall@10  95.7%  results 10.0
hnsw.ef_search=100   p50   1.12 ms  p95   1.66 ms  recall@10  99.8%  results 10.0
hnsw.ef_search=200   p50   2.65 ms  p95   3.09 ms  recall@10  99.8%  results 10.0
```

At the default, the search is about 45 times faster than the exact scan and returns 95.7% of the true neighbors. At 100, it returns almost all of them in about a millisecond. Beyond that you pay more for almost nothing. The dial is smooth, and that's what makes HNSW the default choice: set `ef_search` per query or per transaction (`SET LOCAL hnsw.ef_search = 100`) to buy recall where it matters.

The plan shows an index scan that produces rows already in distance order:

```
 Limit (actual time=0.753..0.767 rows=10.00 loops=1)
   ->  Index Scan using items_embedding_hnsw on items (actual time=0.752..0.766 rows=10.00 loops=1)
         Order By: (embedding <=> (InitPlan 1).col1)
 Execution Time: 0.776 ms
```

The first time this query ran after the build, it took 3.7 ms, because most index pages had to be read from disk. HNSW jumps around the graph, so it needs the index in memory to be fast.

## IVFFlat

IVFFlat takes a different approach. At build time it runs k-means over the existing rows to find `lists` cluster centers and assigns every row to its nearest center. A query compares itself with the centers, picks the `ivfflat.probes` nearest clusters, and scans only those.

```sql
DROP INDEX items_embedding_hnsw;     -- so the planner can't pick it instead
CREATE INDEX items_embedding_ivf ON items USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);
```

This index took 3.2 seconds to build and was 157 MB. pgvector's documentation suggests `lists` of about rows / 1000 up to a million rows. Then:

```bash
java -cp "lib/*" VectorBench.java ivfflat.probes 1 5 10 20
```

| probes | p50 | recall@10 |
|---|---|---|
| 1 | 1.17 ms | 43.7% |
| 5 | 2.07 ms | 60.2% |
| 10 | 2.57 ms | 68.9% |
| 20 | 5.22 ms | 79.8% |

On this data IVFFlat is clearly worse: at the same latency as HNSW with `ef_search` = 100, it finds fewer than two thirds of the true neighbors. Our data has 1,000 topics squeezed into 100 lists, so a query's neighbors are spread over clusters the search doesn't probe. IVFFlat's strengths are elsewhere: a build six times faster and a smaller index.

It has one trap. The clusters are learned from the rows present when the index is built. Build it on an empty table and every row lands in arbitrary lists; load a lot of new kinds of data later and the clusters no longer fit. IVFFlat needs a rebuild when the data drifts, and HNSW doesn't.

```smart header="Check the settings in your version"
pgvector has changed its defaults between releases. In the version used here (pgvector 1.0.0), `SHOW hnsw.ef_search` gave 40, `SHOW hnsw.iterative_scan` gave `strict_order`, and `SHOW ivfflat.probes` gave `-1`. Run `SHOW` in your database rather than trusting an article, and set the values you rely on explicitly.
```

## Filters break the index

Real queries have a `WHERE` clause: this tenant, this product, documents the user may read. That is where approximate indexes surprise people. Go back to HNSW first, since the last section replaced it with IVFFlat:

```sql
DROP INDEX items_embedding_ivf;
SET maintenance_work_mem = '512MB';
CREATE INDEX items_embedding_hnsw ON items USING hnsw (embedding vector_cosine_ops);
```

Now search only tenant 7, which owns about 5% of the rows (about 5,000 of 100,000):

```bash
java -cp "lib/*" -Dtenant=7 VectorBench.java hnsw.ef_search 40 100 400
```

```
hnsw.ef_search=40    p50   3.48 ms  p95   8.00 ms  recall@10  58.8%  results 10.0
hnsw.ef_search=100   p50   3.19 ms  p95   6.47 ms  recall@10  65.0%  results 10.0
hnsw.ef_search=400   p50   6.04 ms  p95   6.76 ms  recall@10  75.9%  results 10.0
```

The exact answer for a tenant is computed the same way, with the index turned off. Recall fell from 95.7% to 58.8% at the default setting, and raising `ef_search` tenfold only got it to 75.9%. The index walks the graph toward the query and then throws away the 95% of candidates that belong to other tenants. Here is the plan for one query against tenant 8, which has no index of its own:

```
   ->  Index Scan using items_embedding_hnsw on items (actual time=0.931..7.760 rows=10.00 loops=1)
         Order By: (embedding <=> (InitPlan 1).col1)
         Filter: (tenant_id = 8)
         Rows Removed by Filter: 174
```

At least the search still returned 10 results, thanks to iterative scans: when the filter removes too many candidates, pgvector continues the search further out in the graph, up to `hnsw.max_scan_tuples` (20,000 here). Turn that off, as older pgvector versions behaved, and see what users would get:

```bash
DB_URL='jdbc:postgresql://localhost:5433/search?options=-c%20hnsw.iterative_scan%3Doff' \
  java -cp "lib/*" -Dtenant=7 VectorBench.java hnsw.ef_search 40 100 400
```

```
hnsw.ef_search=40    p50   0.80 ms  p95   1.12 ms  recall@10  20.1%  results 2.1
hnsw.ef_search=100   p50   1.16 ms  p95   1.63 ms  recall@10  51.0%  results 5.1
hnsw.ef_search=400   p50   5.52 ms  p95   6.21 ms  recall@10  75.9%  results 10.0
```

At the default setting, a user asking for 10 results got 2 on average. The search found 40 candidates, about 5% of them belonged to tenant 7, and the rest were filtered away. Nothing errored, and nothing warned. (With `relaxed_order` instead of `strict_order`, filtered recall was 67.4%, 68.7%, and 74.2% for the same three settings: slightly better at low settings, with results that may come back a little out of order.)

There are three fixes, and they work much better than raising `ef_search`.

**A partial index per large tenant.** An index that contains only tenant 7's rows has no other tenants to filter away:

```sql
CREATE INDEX items_t7_hnsw ON items USING hnsw (embedding vector_cosine_ops) WHERE tenant_id = 7;
```

```
hnsw.ef_search=40    p50   0.43 ms  p95   0.50 ms  recall@10  82.8%  results 10.0
hnsw.ef_search=100   p50   0.70 ms  p95   0.73 ms  recall@10  93.0%  results 10.0
```

It took half a second to build. The query's `WHERE tenant_id = 7` must match the index predicate for the planner to use it. This works for a handful of big tenants or a few fixed categories, not for ten thousand tenants. For many tenants, [partition](info:tenant-isolation) the table by tenant and give each partition its own index.

**Exact search over the filtered rows.** If a filter leaves only a few thousand rows, scanning them exactly is cheap and has perfect recall. Use the B-tree on `tenant_id` and stop the planner from using the vector index. Adding `+ 0` to the sort expression does that, because the index can only produce `embedding <=> ...` order, not that plus zero:

```sql
CREATE INDEX items_tenant_idx ON items (tenant_id);

EXPLAIN ANALYZE
SELECT id FROM items
WHERE tenant_id = 8
ORDER BY (embedding <=> (SELECT embedding FROM queries WHERE id = 1)) + 0
LIMIT 10;
```

```
   ->  Sort (actual time=6.701..6.701 rows=10.00 loops=1)
         Sort Method: top-N heapsort  Memory: 25kB
         ->  Bitmap Heap Scan on items (actual time=0.562..6.543 rows=5054.00 loops=1)
               ->  Bitmap Index Scan on items_tenant_idx (actual time=0.249..0.249 rows=5054.00 loops=1)
 Execution Time: 6.737 ms
```

6.7 ms warm (27.8 ms on the first, cold run), with 100% recall. Comment the `+ 0` in your code so nobody "cleans it up".

**A dedicated system** for very large, heavily filtered corpora, where vector databases that build filtering into the graph walk can help.

```warn header="Never filter after the search"
The worst version of a filter is the one applied in application code: ask the database for the global top 10, then drop the rows the user can't see. On this data, the global top 10 filtered to one tenant left 0.57 results on average. For permissions that is also a security design question, covered in [Retrieval access control](info:retrieval-access-control).
```

## Operating vector indexes

**Memory.** If an HNSW index doesn't fit in memory, every query becomes a series of random disk reads. Watch the index size next to `shared_buffers` and the machine's RAM, and expect slow queries after a restart until the cache warms up.

**Build memory and time.** HNSW builds fast while the graph fits in `maintenance_work_mem`. When it doesn't, Postgres prints `NOTICE: hnsw graph no longer fits into maintenance_work_mem` and the build slows down a lot. Raise `maintenance_work_mem` for the session that builds the index, and on a live table use `CREATE INDEX CONCURRENTLY`, which doesn't block writes but takes longer.

**Updates.** HNSW handles inserts and deletes as they come, though deleted rows leave holes in the graph until VACUUM cleans them up. IVFFlat accepts inserts into its existing clusters and needs a rebuild when the data changes shape.

**Recall is a metric.** An approximate index can lose quality silently: someone lowers `ef_search` to cut latency, a filter gets more selective, the data drifts. Keep a few hundred real queries with their exact answers, as `VectorBench` does, and run them after every change and on a schedule. [A first eval](https://balaji1202.github.io/aiengineering.info/first-eval.html) on aiengineering.info covers measuring the quality the user sees; recall against exact search is the infrastructure part of that.

**A model change is a migration.** Vectors from two different models can't be compared. Switching models means a new column or table, a full re-embed, a new index, and a cutover, as described in [Ingestion pipelines](info:ingestion-pipelines).

## Choosing

| | Exact | HNSW | IVFFlat |
|---|---|---|---|
| Recall | 100% | 95.7% at default, tunable to ~99.8% | tunable, lower at the same speed here |
| Query time (100k rows) | 22–35 ms | about 1 ms | 1–5 ms |
| Build | none | 20 s, bigger than the table | 3 s, about the table's size |
| Changing data | free | handles inserts | rebuild when data drifts |
| Filters | perfect | needs iterative scan, partial indexes, or partitions | similar problems |

Start with exact search while the table is small or the filter is selective. Add HNSW when exact gets too slow, measure recall on your own queries, and give heavy filters their own index or an exact path.

## Summary

- Exact search with `ORDER BY embedding <=> q LIMIT k` is always right and grows linearly with the table: 22–35 ms for 100,000 vectors of 384 dimensions.
- HNSW is a layered graph. `ef_search` trades latency for recall: 0.76 ms at 95.7% and 1.12 ms at 99.8% on our data. It needs memory, and its build is slow.
- IVFFlat clusters the rows and probes the nearest clusters. It builds fast and is smaller, but recall was much lower at the same latency here, and it must be rebuilt when the data drifts.
- The index's operator class must match the query's distance operator, or the index is silently ignored.
- A selective filter after an approximate search loses neighbors and, without iterative scans, returns fewer rows than asked for: 2.1 out of 10 in our test.
- Fix filtered search with a partial index or partition per large tenant, or with exact search over the filtered rows.
- Treat recall as a metric you measure against exact search, before and after every change.
