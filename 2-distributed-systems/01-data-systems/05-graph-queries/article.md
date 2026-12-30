deep: true

---

# Graph data and recursive queries

This is a deep dive: it builds on [data models](info:data-models) and on CTEs from [subqueries and CTEs](info:subqueries-ctes). You can skip it and continue with [storage engines](info:storage-engines).

Trees and graphs are everywhere: an org chart, nested comments, a folder hierarchy, a menu of product categories. Whenever data has relationships of **arbitrary depth**, ordinary joins get awkward, because a join follows a fixed number of hops. "Everyone who reports to this manager, directly or indirectly" has no fixed number of joins. That's the territory of **graph data** and **recursive queries**.

## Graphs

A **graph** is a set of **vertices** (things) and **edges** (relationships between them). Org charts, social networks, permission inheritance, category trees, dependency graphs, fraud rings, and road maps are all graphs. When the relationships are the point of the question ("friends of friends who live in Berlin"), a graph model makes the query natural.

You don't necessarily need a graph database for that. Postgres handles many graph-shaped problems with **recursive common table expressions**: a CTE that refers to its own previous results.

## Recursive CTEs

Create a company of 200,000 employees, about seven reports per manager, in your `lab` database:

```sql
CREATE TABLE emp (id int PRIMARY KEY, manager_id int REFERENCES emp(id), name text NOT NULL);
INSERT INTO emp
SELECT g, CASE WHEN g = 1 THEN NULL ELSE (g - 2) / 7 + 1 END, 'Employee ' || g
FROM generate_series(1, 200000) g;
CREATE INDEX emp_manager_idx ON emp(manager_id);
ANALYZE emp;
```

Everyone under employee 5, at any depth:

```sql
WITH RECURSIVE reports AS (
    SELECT id, 0 AS depth FROM emp WHERE id = 5          -- the starting set
    UNION ALL
    SELECT e.id, r.depth + 1                             -- the step: whoever reports
    FROM emp e JOIN reports r ON e.manager_id = r.id     -- to the previous batch
)
SELECT count(*) - 1 AS people, max(depth) AS levels FROM reports;
```

```
 people | levels 
--------+--------
  19607 |      5
(1 row)

Time: 6.466 ms
```

The shape is always the same: a **starting set**, then a step that produces the next rows from the previous ones, repeated until a step produces nothing. Here the step runs six times, one per level, and each time it's a join against the index on `manager_id`.

Walking **up** the chain of command works the same way, following one parent per step:

```sql
WITH RECURSIVE chain AS (
    SELECT id, manager_id, 0 AS hops FROM emp WHERE id = 150000
    UNION ALL
    SELECT m.id, m.manager_id, c.hops + 1
    FROM emp m JOIN chain c ON m.id = c.manager_id
)
SELECT string_agg(id::text, ' -> ' ORDER BY hops) AS path FROM chain;
```

```
                        path                         
-----------------------------------------------------
 150000 -> 21429 -> 3062 -> 438 -> 63 -> 9 -> 2 -> 1
(1 row)

Time: 0.147 ms
```

And everyone under the CEO, all 200,000 rows, took 68 ms. Walking up touches one row per level; walking down costs time in proportion to the size of the answer.

## Ask for the whole answer

The alternative people write first is a loop in application code: fetch the direct reports, then the reports of each of them, and so on. Here are both, timed in Java against the same table (PostgreSQL JDBC driver 42.7.15):

```java
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.util.ArrayDeque;
import java.util.Deque;

public class Reports {
    public static void main(String[] args) throws Exception {
        String url = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/lab");
        try (Connection db = DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD"))) {
            for (int round = 0; round < 3; round++) {          // the last round is warm
                long t0 = System.nanoTime();
                int loop = viaLoop(db, 5);
                long t1 = System.nanoTime();
                int cte = viaCte(db, 5);
                long t2 = System.nanoTime();
                if (round == 2) {
                    System.out.printf("one query per employee: %,d people, %,d ms%n", loop, (t1 - t0) / 1_000_000);
                    System.out.printf("one recursive query:    %,d people, %,d ms%n", cte, (t2 - t1) / 1_000_000);
                }
            }
        }
    }

    // Walk the tree in Java: one round trip per employee visited.
    static int viaLoop(Connection db, int managerId) throws Exception {
        PreparedStatement ps = db.prepareStatement("SELECT id FROM emp WHERE manager_id = ?");
        Deque<Integer> todo = new ArrayDeque<>();
        todo.push(managerId);
        int count = 0;
        while (!todo.isEmpty()) {
            ps.setInt(1, todo.pop());
            try (ResultSet rs = ps.executeQuery()) {
                while (rs.next()) {
                    todo.push(rs.getInt(1));
                    count++;
                }
            }
        }
        return count;
    }

    // Ask the database for the whole answer.
    static int viaCte(Connection db, int managerId) throws Exception {
        PreparedStatement ps = db.prepareStatement("""
                WITH RECURSIVE reports AS (
                    SELECT id FROM emp WHERE manager_id = ?
                    UNION ALL
                    SELECT e.id FROM emp e JOIN reports r ON e.manager_id = r.id
                )
                SELECT count(*) FROM reports""");
        ps.setInt(1, managerId);
        try (ResultSet rs = ps.executeQuery()) {
            rs.next();
            return rs.getInt(1);
        }
    }
}
```

A typical warm run, with Postgres in Docker on the same laptop:

```
one query per employee: 19,607 people, 836 ms
one recursive query:    19,607 people, 6 ms
```

Over a hundred times slower, and almost all of it is round trips: nearly 20,000 queries, each fast on its own. Across a real network, where a round trip is half a millisecond or more, the loop gets much worse; the single query doesn't change. This is the [N+1 problem](info:n-plus-one) in its recursive form.

SQL is **declarative**: you describe *what* you want, and the database decides *how*: which index, which join method, whether to run in parallel. That leaves the engine free to choose better plans as the data grows, without changing your code. A loop in Java locks in one strategy, usually the slowest.

```warn header="Cycles"
If the data can contain a cycle (a folder that's its own ancestor, a manager who reports to their own report), a `UNION ALL` recursive query never finishes: it keeps going round the loop. Protect every recursive query over data you don't fully control: use `UNION` instead of `UNION ALL` (it discards rows already produced), track the path and stop at repeats, use Postgres's `CYCLE` clause, or cap the depth. And set a `statement_timeout`. The first task breaks the org chart on purpose.
```

## When to reach for a graph database

Recursive queries handle hierarchies of moderate size very well. A dedicated graph database (Neo4j with its Cypher query language, or others) becomes attractive when:

- the questions are mostly about relationships, many hops deep, and varied ("accounts that share a device or an address with a flagged account, within three hops");
- the edges have many types, and queries match patterns across them;
- recursive SQL has become hard to write and slow even with the right indexes.

For an org chart, a category tree, or nested comments, that's rarely the case. Don't add a whole new system for a hierarchy a recursive query handles in milliseconds.

## Summary

- A graph is vertices and edges; hierarchies are the most common graphs in applications.
- A recursive CTE has a starting set and a step, repeated until the step returns nothing, so it handles any depth.
- With an index on `manager_id`, finding 19,607 indirect reports took about 6 ms, and the chain of command 0.15 ms.
- Walking the tree in application code took over 100 times longer: one round trip per employee. Ask the database for the whole answer.
- Guard recursive queries against cycles (`UNION`, a path check, the `CYCLE` clause, a depth limit) and set a timeout.
