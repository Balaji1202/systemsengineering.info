# Authentication and authorization

A login screen checks a password and lets the user in. That's **authentication**, proving who someone is. But hiding a page or a button from users who shouldn't use it protects nothing, because anyone can call the API directly. What actually protects data is **authorization** on the server: deciding whether *this* user may do *this* thing to *this* object.

The two are easy to confuse and easy to get half right. A system can be perfect at the first and broken at the second, and that combination is the most common serious bug in web APIs.

## Two questions

- **Authentication** (authn): *who are you?* Answered with a password, a passkey, a token, a certificate.
- **Authorization** (authz): *what may you do?* Answered per action and per object, on every request.

HTTP has a status code for each failure. `401 Unauthorized` (despite the name) means "I don't know who you are": the credential is missing or invalid. `403 Forbidden` means "I know who you are, and you may not do this."

## The bug that is everywhere

An endpoint takes an id, the user is logged in, and the server returns the object **without checking that it belongs to that user**. Change the id in the URL and you read someone else's data. It's called **IDOR** (insecure direct object reference), and the OWASP API Security Top 10 lists it first as **BOLA** (broken object-level authorization).

Here's the bug with a real database. Alice is logged in and asks for order 2, which belongs to Bob. Postgres runs as in [Setup](info:setup), with the driver in `lib` as in [SQL from Java](info:sql-from-java). The examples in this chapter drop and create their own tables, so give them a scratch database of their own; Part 1's `shop` database already has an `orders` table that other tables reference:

```bash
docker exec -it se-postgres psql -U postgres -c 'CREATE DATABASE security'
```

Then run:

```java
import java.sql.*;
import java.util.Optional;

public class Orders {
    record Order(long id, String owner, int totalCents) {}

    // VULNERABLE: authenticated, parameterized, and still leaks other people's orders
    static Optional<Order> findVulnerable(Connection db, String user, long id) throws SQLException {
        try (var st = db.prepareStatement("SELECT id, owner, total_cents FROM orders WHERE id = ?")) {
            st.setLong(1, id);
            return one(st);
        }
    }

    // SAFE: ownership is part of the query, so a foreign order looks exactly like a missing one
    static Optional<Order> findSafe(Connection db, String user, long id) throws SQLException {
        try (var st = db.prepareStatement(
                "SELECT id, owner, total_cents FROM orders WHERE id = ? AND owner = ?")) {
            st.setLong(1, id);
            st.setString(2, user);
            return one(st);
        }
    }

    static Optional<Order> one(PreparedStatement st) throws SQLException {
        try (ResultSet rs = st.executeQuery()) {
            return rs.next()
                    ? Optional.of(new Order(rs.getLong(1), rs.getString(2), rs.getInt(3)))
                    : Optional.empty();
        }
    }

    public static void main(String[] args) throws Exception {
        String url = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/security");
        try (Connection db = DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD"))) {
            try (Statement st = db.createStatement()) {
                st.execute("DROP TABLE IF EXISTS orders");
                st.execute("CREATE TABLE orders (id bigint PRIMARY KEY, owner text NOT NULL, total_cents int NOT NULL)");
                st.execute("INSERT INTO orders VALUES (1, 'alice', 1999), (2, 'bob', 25000)");
            }
            // alice is logged in and asks for order 2, which is bob's
            System.out.println("vulnerable: " + findVulnerable(db, "alice", 2));
            System.out.println("safe:       " + findSafe(db, "alice", 2));
            System.out.println("own order:  " + findSafe(db, "alice", 1));
        }
    }
}
```

```bash
java -cp 'lib/*' Orders.java
```

```
vulnerable: Optional[Order[id=2, owner=bob, totalCents=25000]]
safe:       Optional.empty
own order:  Optional[Order[id=1, owner=alice, totalCents=1999]]
```

The vulnerable method is authenticated (we know it's Alice), parameterized (no [SQL injection](info:injection-ssrf)) and validated, and it still hands Bob's order to Alice. The fix is one condition **in the query**. Notice that the safe version can't tell "doesn't exist" from "not yours", and that's deliberate: the API should answer `404` for both, because a `403` would confirm that order 2 exists.

```warn header="Unguessable ids are not authorization"
Random UUIDs make ids hard to guess, but ids leak: in emails, logs, screenshots, shared links and `Referer` headers. Once someone has the id, the UUID protects nothing. Use unguessable ids *and* check ownership.
```

## Other ways authorization breaks

- **Function-level**: a regular user calls `POST /admin/users/42/delete` because only the menu hides it.
- **Mass assignment**: `PATCH /me` binds every field of the JSON body, including `{"role": "admin"}`.
- **Secondary paths**: the list endpoint checks ownership; the export, the search, the bulk delete and the WebSocket don't.
- **Identity from the request**: the handler trusts `X-User-Id` or a `tenantId` field in the body instead of the verified credential.
- **Stale permissions**: a user removed from a team keeps a valid token for an hour. [Sessions](info:sessions-csrf) covers revocation.

## Designing authorization

**Put the decision in one place.** One function or policy layer, `can(user, action, resource)`, used by every endpoint. Scattered `if` statements are the ones that get forgotten on the fifth endpoint.

**Deny by default.** A new endpoint is closed until someone writes a rule that opens it.

**Take identity from the verified credential, never from the request.** The user id and the tenant come from the validated token or session, not from the JSON.

**Check at the data layer.** Scope queries by owner or tenant (`WHERE tenant_id = ?`). Then a forgotten check in a handler returns nothing instead of everything.

**Choose a model that fits.** **RBAC** (role-based: viewer, editor, admin) is the usual start. **ABAC** (attribute-based) decides from attributes of the user, resource and context: department, region, time. **ReBAC** (relationship-based) derives access from relationships, such as "members of the team that owns this project", as in Google's Zanzibar paper and the systems inspired by it. Start with roles plus ownership checks; move on when the rules outgrow them.

**Least privilege, for code as well as people.** The same rule applies to everything that holds a permission: a user's token gets the scopes its job needs, the API's database user can read and write its own tables but not drop them, the worker gets a different database user from the API, and a CI job's token can read the repository but not push to it. When one of them is compromised, its permissions are the blast radius. [IAM](info:iam) applies this to cloud permissions in depth.

**Test authorization explicitly.** For every endpoint, call it as nobody, as the owner, as another user, as another tenant, and as an admin, and assert the status code each time. This **authorization matrix** is one of the most valuable tests you can write, because a missing check is invisible in normal use.

In Spring, these checks are usually expressed with Spring Security's method security; see [Spring Security](https://balaji1202.github.io/java.info/spring-security.html). The principles above don't change with the framework.

## Row-level security in Postgres

Scoping every query by owner works until someone writes a query without the scope. Postgres can enforce the rule itself with **row-level security** (RLS): a policy attached to the table that the database adds to every query, whoever wrote it.

```sql
ALTER TABLE orders ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_orders ON orders
    USING (owner = current_setting('app.user_name', true));
```

The application sets `app.user_name` at the start of each transaction, and from then on even `SELECT * FROM orders` returns only that user's rows. Two conditions make it work: the setting must be transaction-local, so it can't leak to the next request on a pooled connection, and the application must connect as an ordinary role, because superusers and the table's owner skip policies. [Tenant isolation](info:tenant-isolation) builds RLS step by step, with the traps and a Java helper.

RLS is a second layer, not a replacement for ownership checks in your code: with it, a forgotten `WHERE` clause fails closed instead of open.

## The frontend's part

Your UI should reflect permissions, hiding what a user can't do, **for usability only**. Treat it as a convenience, never as protection. And when you fetch data, handle `403` and `404` gracefully: the server may refuse what the UI asked for, and that's the system working.

## Summary

- Authentication says who the caller is; authorization decides what they may do to which object. Answer `401` for an unknown caller, `403` for a known one without permission.
- Broken object-level authorization (IDOR) is the most common serious API bug: a logged-in user reads another user's object by changing an id. Put the ownership condition in the query.
- Return `404` for objects the user may not see, so you don't confirm they exist. Unguessable ids don't replace checks.
- Watch function-level checks, mass assignment, secondary paths and identity taken from the request body.
- Centralize the decision, deny by default, take identity from the verified credential, scope queries by owner or tenant, and give every person and service the least privilege it needs.
- Postgres row-level security makes a forgotten filter fail closed, as long as the app connects as an ordinary role.
- Test with an authorization matrix: every endpoint, every kind of caller.
