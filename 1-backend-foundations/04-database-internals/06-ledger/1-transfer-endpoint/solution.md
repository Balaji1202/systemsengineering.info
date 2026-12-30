```java
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;

import javax.sql.DataSource;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.sql.SQLException;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.Executors;

// POST /transfers with an Idempotency-Key header and a form body: from=1&to=2&amount=500
// Uses Ledger.java from the same directory.
public class TransferServer {

    static void send(HttpExchange ex, int status, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        ex.getResponseHeaders().set("Content-Type", "application/json");
        ex.sendResponseHeaders(status, bytes.length);
        try (var out = ex.getResponseBody()) {
            out.write(bytes);
        }
    }

    static Map<String, String> form(String body) {
        var map = new HashMap<String, String>();
        for (String pair : body.split("&")) {
            String[] kv = pair.split("=", 2);
            if (kv.length == 2) {
                map.put(kv[0], URLDecoder.decode(kv[1], StandardCharsets.UTF_8));
            }
        }
        return map;
    }

    // The transfer stored under this key, or null: "id from to amount".
    static long[] stored(DataSource ds, String key) throws SQLException {
        try (var c = ds.getConnection();
             var ps = c.prepareStatement("SELECT id, from_id, to_id, amount FROM transfers WHERE idem_key = ?")) {
            ps.setString(1, key);
            try (var rs = ps.executeQuery()) {
                return rs.next() ? new long[] {rs.getLong(1), rs.getLong(2), rs.getLong(3), rs.getLong(4)} : null;
            }
        }
    }

    static void handle(HttpExchange ex, DataSource ds) throws IOException {
        try (ex) {
            if (!ex.getRequestMethod().equals("POST")) {
                send(ex, 405, "{\"error\":\"use POST\"}");
                return;
            }
            String key = ex.getRequestHeaders().getFirst("Idempotency-Key");
            if (key == null || key.isBlank() || key.length() > 100) {
                send(ex, 400, "{\"error\":\"Idempotency-Key header required\"}");
                return;
            }
            int from, to;
            long amount;
            try {
                var f = form(new String(ex.getRequestBody().readAllBytes(), StandardCharsets.UTF_8));
                from = Integer.parseInt(f.get("from"));
                to = Integer.parseInt(f.get("to"));
                amount = Long.parseLong(f.get("amount"));
            } catch (RuntimeException e) {
                send(ex, 400, "{\"error\":\"expected from, to and amount\"}");
                return;
            }
            if (amount <= 0 || from == to) {
                send(ex, 400, "{\"error\":\"amount must be positive and accounts different\"}");
                return;
            }
            var result = Ledger.transfer(ds, key, from, to, amount);
            if (result == Ledger.Result.INSUFFICIENT_FUNDS) {
                send(ex, 409, "{\"error\":\"insufficient funds\"}");
                return;
            }
            long[] t = stored(ds, key);
            if (t[1] != from || t[2] != to || t[3] != amount) {
                send(ex, 422, "{\"error\":\"Idempotency-Key was used for a different transfer\"}");
                return;
            }
            send(ex, 200, "{\"transfer_id\":" + t[0] + ",\"replayed\":" + (result == Ledger.Result.DUPLICATE) + "}");
        } catch (SQLException e) {
            send(ex, 500, "{\"error\":\"database error\"}");
        }
    }

    public static void main(String[] args) throws IOException {
        var config = new HikariConfig();
        config.setJdbcUrl(System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/ledger"));
        config.setUsername("postgres");
        config.setPassword(System.getenv("PGPASSWORD"));
        config.setMaximumPoolSize(20);
        var ds = new HikariDataSource(config);

        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 8080), 0);
        server.createContext("/transfers", ex -> handle(ex, ds));
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        server.start();
        System.out.println("listening on http://127.0.0.1:8080/transfers");
    }
}
```

Run `java -cp "lib/*" TransferServer.java` on fresh tables and, in another terminal:

```bash
U=http://127.0.0.1:8080/transfers
curl -s -w ' %{http_code}\n' -X POST $U -H 'Idempotency-Key: 7f3c9a10' -d 'from=1&to=2&amount=2500'
curl -s -w ' %{http_code}\n' -X POST $U -H 'Idempotency-Key: 7f3c9a10' -d 'from=1&to=2&amount=2500'
curl -s -w ' %{http_code}\n' -X POST $U -H 'Idempotency-Key: 7f3c9a10' -d 'from=1&to=2&amount=9999'
curl -s -w ' %{http_code}\n' -X POST $U -H 'Idempotency-Key: b81e44d2' -d 'from=3&to=4&amount=500000'
curl -s -w ' %{http_code}\n' -X POST $U -d 'from=3&to=4&amount=5'
```

```
{"transfer_id":1,"replayed":false} 200
{"transfer_id":1,"replayed":true} 200
{"error":"Idempotency-Key was used for a different transfer"} 422
{"error":"insufficient funds"} 409
{"error":"Idempotency-Key header required"} 400
```

Account 1 is down 2500 and account 2 up 2500, once, and `entries` holds exactly two rows for transfer 1.

Design notes:

- The repeated request returns the *same* status and transfer id. That's what makes retries safe for the client: it can't tell, and doesn't need to know, whether its first attempt got through.
- Comparing the stored request with the new one catches a client bug (one key reused for two payments) instead of silently returning the first payment's result. Payment APIs do the same, often by storing a hash of the request body with the key.
- The JSON is built by hand to keep the example dependency-free; with Jackson you'd serialize a record instead.
- In production you'd also expire old keys (for example after 24 hours or 30 days) and return a stored copy of the original response rather than rebuilding it.
