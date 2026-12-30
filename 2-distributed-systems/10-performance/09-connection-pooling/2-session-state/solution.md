```java
import java.sql.*;

public class SessionLeak {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:6432/tenantdemo");

    public static void main(String[] args) throws Exception {
        String pw = System.getenv("PGPASSWORD");
        try (var alice = DriverManager.getConnection(URL, "postgres", pw);
             var bob = DriverManager.getConnection(URL, "postgres", pw)) {
            alice.createStatement().execute("SET app.tenant = 'acme'");        // session-level
            System.out.println("bob sees tenant: " + tenant(bob));

            alice.createStatement().execute("RESET app.tenant");
            alice.setAutoCommit(false);
            alice.createStatement().execute("SET LOCAL app.tenant = 'acme'");  // transaction-level
            System.out.println("alice sees tenant: " + tenant(alice));
            alice.commit();
            System.out.println("bob sees tenant: " + tenant(bob));
        }
    }

    static String tenant(Connection c) throws SQLException {
        var rs = c.createStatement().executeQuery("SELECT current_setting('app.tenant', true)");
        rs.next();
        return "'" + rs.getString(1) + "'";
    }
}
```

```
bob sees tenant: 'acme'
alice sees tenant: 'acme'
bob sees tenant: ''
```

Bob sees alice's tenant. In autocommit mode, each statement is its own transaction, and PgBouncer handed bob the same server connection alice had just used, with her session setting still on it. If row-level security policies read `app.tenant`, bob would now see acme's rows: a data leak between customers, not a performance bug.

`SET LOCAL` lasts only until the end of the current transaction, so it's gone before the server connection goes back to the pool. Set the tenant with `SET LOCAL` (or `set_config('app.tenant', ?, true)`, which can take a bind parameter) at the start of every transaction.
