Two dynamic proxies: one for the connection, which wraps every `PreparedStatement` it hands out, and one for the statement, which counts calls whose name starts with `execute`:

```java
import java.lang.reflect.*;
import java.sql.*;
import java.util.concurrent.atomic.AtomicInteger;

public class QueryCount {
    static final AtomicInteger QUERIES = new AtomicInteger();

    static Connection counting(Connection real) {
        return (Connection) Proxy.newProxyInstance(Connection.class.getClassLoader(),
            new Class<?>[] {Connection.class}, (proxy, m, args) -> {
                Object result = invoke(real, m, args);
                if (result instanceof PreparedStatement ps) return countingStatement(ps);
                return result;
            });
    }

    static PreparedStatement countingStatement(PreparedStatement real) {
        return (PreparedStatement) Proxy.newProxyInstance(PreparedStatement.class.getClassLoader(),
            new Class<?>[] {PreparedStatement.class}, (proxy, m, args) -> {
                if (m.getName().startsWith("execute")) QUERIES.incrementAndGet();
                return invoke(real, m, args);
            });
    }

    static Object invoke(Object target, Method m, Object[] args) throws Throwable {
        try {
            return m.invoke(target, args);
        } catch (InvocationTargetException e) {
            throw e.getCause();             // rethrow the driver's own SQLException
        }
    }

    public static void main(String[] args) throws Exception {
        String url = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/perf");
        try (var conn = counting(DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD")))) {
            for (String name : new String[] {"nPlusOne", "join", "batched"}) {
                QUERIES.set(0);
                var method = NPlusOne.class.getDeclaredMethod(name, Connection.class);
                method.setAccessible(true);
                method.invoke(null, conn);
                int count = QUERIES.get();
                System.out.printf("%-9s %3d queries %s%n", name, count, count <= 3 ? "OK" : "FAIL: budget is 3");
            }
        }
    }
}
```

Compile it together with `NPlusOne.java` and run it (`javac -cp "lib/*" -d out NPlusOne.java QueryCount.java`, then `java -cp "out:lib/*" QueryCount`):

```
nPlusOne  101 queries FAIL: budget is 3
join        1 queries OK
batched     2 queries OK
```

In a real project the same check goes into a JUnit test around the endpoint's service method, with an assertion instead of a print. A count is exact: the test never flakes, and it catches an N+1 the day someone adds it, on a laptop where the timing would look fine. In a Spring application you'd count with a `DataSource` wrapper (for example the datasource-proxy library) or Hibernate's statistics instead of hand-written proxies.
