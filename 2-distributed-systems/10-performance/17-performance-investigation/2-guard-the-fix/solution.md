With the `QueryCount.counting(...)` wrapper from the N+1 task (a `Connection` proxy that counts `execute*` calls on its statements):

```java
import java.sql.*;

public class OrdersQueryBudget {
    public static void main(String[] args) throws Exception {
        String url = "jdbc:postgresql://localhost:55432/w11";
        try (var conn = QueryCount.counting(DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD")))) {
            QueryCount.QUERIES.set(0);
            String body = OrdersService.joined(conn);          // try OrdersService.nPlusOne(conn)
            int queries = QueryCount.QUERIES.get();
            if (queries > 1) {
                throw new AssertionError("GET /orders ran " + queries + " queries; budget is 1. "
                    + "A query inside the result loop (N+1) is the usual cause.");
            }
            System.out.println("OK: " + queries + " query, " + body.length() + " bytes");
        }
    }
}
```

With `joined`:

```
OK: 1 query, 5422 bytes
```

With `nPlusOne`:

```
Exception in thread "main" java.lang.AssertionError: GET /orders ran 101 queries; budget is 1. A query inside the result loop (N+1) is the usual cause.
```

A timing test is worse in every way that matters here. On a developer's laptop, against a local database, the N+1 version takes about 5 ms and would **pass** a 20 ms threshold; the bug only shows with real network round trips. On a shared CI runner, the correct version would sometimes take longer than 20 ms and **fail** for no reason. The query count is exact on any machine, and it describes the actual defect.
