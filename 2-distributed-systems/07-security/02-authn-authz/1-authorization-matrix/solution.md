The decision lives in one `can` method, and the handler answers `404` whenever the caller may not even *read* the order, so a customer can't learn whether someone else's order exists. A customer who may read the order but not delete it gets `403`.

```java
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.Map;

public class AuthzMatrix {
    record User(String name, String role) {}
    record Order(long id, String owner) {}

    // stand-ins for a token validator and a database
    static final Map<String, User> TOKENS = Map.of(
            "t-alice", new User("alice", "customer"),
            "t-bob", new User("bob", "customer"),
            "t-admin", new User("root", "admin"));
    static final Map<Long, Order> ORDERS = Map.of(1L, new Order(1, "alice"), 2L, new Order(2, "bob"));

    // the one place where the decision is made; deny by default
    static boolean can(User u, String action, Order o) {
        return switch (action) {
            case "read" -> u.role().equals("admin") || o.owner().equals(u.name());
            case "delete" -> u.role().equals("admin");
            default -> false;
        };
    }

    static void handle(HttpExchange ex) throws IOException {
        String auth = ex.getRequestHeaders().getFirst("Authorization");
        User user = auth == null ? null : TOKENS.get(auth.replace("Bearer ", ""));
        if (user == null) { send(ex, 401); return; }
        long id = Long.parseLong(ex.getRequestURI().getPath().replaceAll(".*/", ""));
        Order order = ORDERS.get(id);
        String action = ex.getRequestMethod().equals("DELETE") ? "delete" : "read";
        if (order == null || !can(user, "read", order)) { send(ex, 404); return; }   // don't confirm existence
        if (!can(user, action, order)) { send(ex, 403); return; }
        send(ex, action.equals("delete") ? 204 : 200);
    }

    static void send(HttpExchange ex, int status) throws IOException {
        ex.sendResponseHeaders(status, -1);
        ex.close();
    }

    public static void main(String[] args) throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress("localhost", 8081), 0);
        server.createContext("/orders/", AuthzMatrix::handle);
        server.start();

        // caller -> expected status for: GET /orders/1 (alice's), GET /orders/2 (bob's), DELETE /orders/1
        var expected = java.util.List.of(
                Map.entry("anonymous", new int[]{401, 401, 401}),
                Map.entry("t-alice", new int[]{200, 404, 403}),
                Map.entry("t-bob", new int[]{404, 200, 404}),
                Map.entry("t-admin", new int[]{200, 200, 204}));
        String[][] calls = {{"GET", "/orders/1"}, {"GET", "/orders/2"}, {"DELETE", "/orders/1"}};

        HttpClient http = HttpClient.newHttpClient();
        int failures = 0;
        for (var e : expected) {
            for (int i = 0; i < calls.length; i++) {
                var b = HttpRequest.newBuilder(URI.create("http://localhost:8081" + calls[i][1]))
                        .method(calls[i][0], HttpRequest.BodyPublishers.noBody());
                if (!e.getKey().equals("anonymous")) b.header("Authorization", "Bearer " + e.getKey());
                int got = http.send(b.build(), HttpResponse.BodyHandlers.discarding()).statusCode();
                boolean ok = got == e.getValue()[i];
                if (!ok) failures++;
                System.out.printf("%-10s %-6s %-10s expected %d got %d %s%n", e.getKey(), calls[i][0],
                        calls[i][1], e.getValue()[i], got, ok ? "" : "  <-- FAIL");
            }
        }
        System.out.println(failures == 0 ? "matrix passed" : failures + " failures");
        server.stop(0);
    }
}
```

```
anonymous  GET    /orders/1  expected 401 got 401 
anonymous  GET    /orders/2  expected 401 got 401 
anonymous  DELETE /orders/1  expected 401 got 401 
t-alice    GET    /orders/1  expected 200 got 200 
t-alice    GET    /orders/2  expected 404 got 404 
t-alice    DELETE /orders/1  expected 403 got 403 
t-bob      GET    /orders/1  expected 404 got 404 
t-bob      GET    /orders/2  expected 200 got 200 
t-bob      DELETE /orders/1  expected 404 got 404 
t-admin    GET    /orders/1  expected 200 got 200 
t-admin    GET    /orders/2  expected 200 got 200 
t-admin    DELETE /orders/1  expected 204 got 204 
matrix passed
```

To see the test earn its keep, "forget" the ownership check (make `read` return `true`) and run it again: Alice's and Bob's cross reads turn into `FAIL` lines. In a real project the same table drives a JUnit parameterized test.
