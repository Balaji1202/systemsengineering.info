# Tenant isolation

A great deal of business software is **SaaS**: one deployment that serves many customer companies. Each customer company is a **tenant**. Acme and Globex both log in to the same app, at the same URL, served by the same processes, reading from the same database. Neither must ever see the other's data.

A small version of the problem exists in any app with logins. A dashboard that shows "your projects" filters by the logged-in user, and a bug in that filter shows someone else's projects. In a multi-tenant system the same bug shows another *company's* data, and that is the kind of incident customers leave over and regulators hear about. So tenant isolation isn't a filter you remember to add. It's a property you build into every layer: the database, caches, queues, search indexes and, once you add AI features, the agent's tools.

This chapter is about building SaaS that serves many tenants and plugs into *their* tools: this article covers isolation, the next ones cover [connecting to customers' SaaS accounts](info:saas-oauth-tokens), [webhooks](info:webhooks) and [calling third-party APIs within their rate limits](info:external-rate-limits).

## Three tenancy models

There are three common ways to lay out tenant data in a relational database.

![Shared tables, schema per tenant, database per tenant](tenant-isolation-models.svg)

**Shared tables.** Every table has a `tenant_id` column, and every query filters on it. One schema, one migration, one connection pool. This is where almost every SaaS product starts.

**Schema per tenant.** Each tenant gets its own Postgres schema (`acme.tickets`, `globex.tickets`) in a shared database. The app picks the schema per request with `SET search_path`. A forgotten filter can't leak rows, because the other tenant's rows are in a different table.

**Database per tenant.** Each tenant gets its own database, often on its own server. This is the strongest isolation: separate backups, separate resource limits, and a database that can live in the region the customer asks for.

The trade-offs:

| | Shared tables | Schema per tenant | Database per tenant |
|---|---|---|---|
| Isolation | Logical, enforced by your code (or RLS) | Separate tables, shared server | Separate databases or servers |
| Cost per tenant | Lowest | Low | Highest |
| Migrations | Once | Once per schema | Once per database |
| Tenants per server | As many as the hardware holds | Thousands of schemas start to hurt (catalog size, migration time) | One, or a few |
| Cross-tenant queries (analytics, admin) | Easy | Hard | Hard |
| Noisy neighbors | Share everything | Share CPU, memory, I/O | Isolated |
| Per-tenant restore, region, encryption key | Hard | Possible | Easy |

Real products mix them. A common shape: all small tenants in shared tables, and a few large or regulated customers on their own database, with a routing table that says which database each tenant lives in. The rest of this article assumes shared tables, because they need the most care.

```smart header="Where the tenant id comes from"
The tenant id is never a request parameter the client chooses. It comes from the authenticated identity: the session or the token's claims ([authentication and authorization](info:authn-authz)). A request that says `?tenant=globex` from an Acme user is either ignored or rejected. The same rule will matter again when an AI agent makes the request.
```

## The filter you will forget

With shared tables, every query needs `WHERE tenant_id = ?`. Every one. The list endpoint, the export job, the admin search, the join three levels deep in a report. Code review catches most omissions. "Most" is the problem: one missing filter in a hundred queries is one data leak.

So add a second layer that doesn't rely on remembering: the database itself refuses to return another tenant's rows.

## Row-level security

Postgres **row-level security** (RLS) attaches a policy to a table. Every query against the table gets the policy's condition added to it, whatever the query says.

To follow along, create a database for this chapter in the `se-postgres` container from [setup](info:setup), and connect to it as `postgres`:

```bash
docker exec se-postgres psql -U postgres -c "CREATE DATABASE saas"
docker exec -it se-postgres psql -U postgres -d saas
```

Here is a shared `tickets` table:

```sql
CREATE TABLE tenants (
    id   uuid PRIMARY KEY,
    name text NOT NULL
);

CREATE TABLE tickets (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES tenants,
    title     text NOT NULL,
    status    text NOT NULL DEFAULT 'open'
);
CREATE INDEX ON tickets (tenant_id, status);

INSERT INTO tenants VALUES
    ('11111111-1111-1111-1111-111111111111', 'Acme'),
    ('22222222-2222-2222-2222-222222222222', 'Globex');
INSERT INTO tickets (tenant_id, title) VALUES
    ('11111111-1111-1111-1111-111111111111', 'Invoice PDF is blank'),
    ('11111111-1111-1111-1111-111111111111', 'SSO login loops'),
    ('22222222-2222-2222-2222-222222222222', 'Export times out');
```

The policy needs to know which tenant the current request is for. The usual way is a **custom session setting**: a variable with a dotted name, like `app.tenant_id`, that the application sets and the policy reads with `current_setting`:

```sql
ALTER TABLE tickets ENABLE ROW LEVEL SECURITY;

CREATE POLICY tenant_isolation ON tickets
    USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);

CREATE ROLE tenant_app LOGIN PASSWORD 'pw';   -- a local demo password
GRANT SELECT, INSERT, UPDATE, DELETE ON tickets TO tenant_app;
GRANT SELECT ON tenants TO tenant_app;
```

`USING` filters the rows a query can see (and update or delete). `WITH CHECK` validates the rows a query writes. The second argument to `current_setting`, `true`, means "return null instead of failing if the setting doesn't exist". When the setting is missing, the condition is `tenant_id = NULL`, which is never true, so a query with no tenant sees nothing. That's the safe default.

The `NULLIF(..., '')` isn't decoration. Once a session has set `app.tenant_id` with `SET LOCAL` and the transaction has ended, Postgres keeps the variable around with an empty value, not null. Without `NULLIF`, the next query on that connection fails with `invalid input syntax for type uuid: ""`. It is an easy error to hit, and it only shows up on reused connections.

Connect as `tenant_app` and try it:

```bash
docker exec -it -e PGPASSWORD=pw se-postgres psql -h localhost -U tenant_app -d saas
```

```sql
SELECT title FROM tickets;
```

```
 title
-------
(0 rows)
```

No tenant set, no rows. Now set the tenant for one transaction:

```sql
BEGIN;
SET LOCAL app.tenant_id = '11111111-1111-1111-1111-111111111111';
SELECT tenant_id, title FROM tickets;
COMMIT;
```

```
              tenant_id               |        title
--------------------------------------+----------------------
 11111111-1111-1111-1111-111111111111 | Invoice PDF is blank
 11111111-1111-1111-1111-111111111111 | SSO login loops
(2 rows)
```

As Globex, updating an Acme ticket or inserting a row for Acme fails:

```sql
BEGIN;
SET LOCAL app.tenant_id = '22222222-2222-2222-2222-222222222222';
UPDATE tickets SET status = 'closed' WHERE title = 'SSO login loops';
INSERT INTO tickets (tenant_id, title)
VALUES ('11111111-1111-1111-1111-111111111111', 'Planted ticket');
ROLLBACK;
```

```
UPDATE 0
ERROR:  new row violates row-level security policy for table "tickets"
```

The update matched zero rows: Acme's ticket is invisible to Globex, so there's nothing to update. The insert is rejected by `WITH CHECK`.

```warn header="Who RLS doesn't apply to"
Superusers and roles with `BYPASSRLS` skip every policy. So does the **table's owner**, unless you run `ALTER TABLE tickets FORCE ROW LEVEL SECURITY`. On a test run, connecting as the owner returned all 3 rows despite the policy. The application must connect as a role that owns nothing and isn't a superuser; migrations run as a separate owner role.
```

Two more properties to know. RLS is checked per row, so the `(tenant_id, ...)` index matters as much as before: the policy's condition is added to the query and can use it, but run [`EXPLAIN`](info:query-plans) on your hot queries to be sure. And constraint checks (unique keys, foreign keys) bypass RLS, which the first task below shows the consequence of.

## Setting the tenant from Java

The setting must be **transaction-local**. Your app uses a [connection pool](https://balaji1202.github.io/java.info/connection-pool.html): the connection that served Acme's request a moment ago serves Globex's next. A session-level `SET app.tenant_id` stays on the connection, and the next request that forgets to set it runs as Acme. `set_config(name, value, true)` (the SQL-function form of `SET LOCAL`) resets automatically at commit or rollback.

So wrap every tenant's database work in one helper that opens a transaction, sets the tenant, runs the work and commits:

```java
import java.sql.*;
import java.util.*;

public class TenantTickets {
    static final String ACME   = "11111111-1111-1111-1111-111111111111";
    static final String GLOBEX = "22222222-2222-2222-2222-222222222222";

    interface Work<T> { T run(Connection c) throws SQLException; }

    // Every query for a tenant goes through here.
    static <T> T inTenant(Connection c, String tenantId, Work<T> work) throws SQLException {
        c.setAutoCommit(false);
        try (var ps = c.prepareStatement("SELECT set_config('app.tenant_id', ?, true)")) {
            ps.setString(1, tenantId);          // true = local: reset at commit or rollback
            ps.execute();
            T result = work.run(c);
            c.commit();
            return result;
        } catch (SQLException e) {
            c.rollback();
            throw e;
        }
    }

    static List<String> titles(Connection c) throws SQLException {
        var out = new ArrayList<String>();
        try (var rs = c.createStatement().executeQuery("SELECT title FROM tickets ORDER BY id")) {
            while (rs.next()) out.add(rs.getString(1));
        }
        return out;
    }

    public static void main(String[] args) throws SQLException {
        String url = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/saas");
        try (Connection c = DriverManager.getConnection(url, "tenant_app", System.getenv("PGPASSWORD"))) {
            System.out.println("Acme:      " + inTenant(c, ACME, TenantTickets::titles));
            System.out.println("Globex:    " + inTenant(c, GLOBEX, TenantTickets::titles));
            System.out.println("No tenant: " + titles(c));    // same connection, setting is gone

            try {
                inTenant(c, GLOBEX, conn -> {
                    try (var ps = conn.prepareStatement(
                            "INSERT INTO tickets (tenant_id, title) VALUES (?::uuid, ?)")) {
                        ps.setString(1, ACME);
                        ps.setString(2, "Planted ticket");
                        return ps.executeUpdate();
                    }
                });
            } catch (SQLException e) {
                System.out.println("Cross-tenant insert: " + e.getMessage());
            }
        }
    }
}
```

Run it with the PostgreSQL JDBC driver on the class path (`org.postgresql:postgresql:42.7.15`) and `tenant_app`'s demo password in `PGPASSWORD`:

```bash
PGPASSWORD=pw java -cp 'lib/*' TenantTickets.java
```


```
Acme:      [Invoice PDF is blank, SSO login loops]
Globex:    [Export times out]
No tenant: []
Cross-tenant insert: ERROR: new row violates row-level security policy for table "tickets"
```

One connection served all three, as a pooled connection would, and the "no tenant" query saw nothing: the setting didn't survive the previous transaction. In a Spring app the same idea lives in one place, for example an aspect or a `DataSource` wrapper that runs `set_config` at the start of each [transaction](https://balaji1202.github.io/java.info/transactions.html), with the tenant id taken from the security context. Transaction-local settings also work through PgBouncer in transaction pooling mode, where session-level `SET` doesn't.

RLS doesn't replace the `WHERE tenant_id = ?` in your queries. Keep writing it: it documents intent and helps the planner. RLS is the net under it.

## Beyond the database

The database is the layer people remember. Leaks happen in the others, because each one has its own idea of a key.

**Caches.** A cache key like `ticket:42` or `report:monthly` is shared by every tenant. Put the tenant in every key, first: `t:{tenantId}:report:monthly`. Better, make it impossible to forget: a small `TenantCache` wrapper that takes the tenant from the request context and builds the prefix itself, so the raw [Redis](info:redis) client isn't used directly in feature code. A tenant prefix also lets you evict one tenant (`SCAN` with `MATCH t:{id}:*`) when they leave.

**Queues and jobs.** A message on a [queue](info:message-queues) is processed later, by a worker with no HTTP request and no logged-in user. Put `tenant_id` in every message, and have the worker set the tenant context (including `app.tenant_id`) from it before doing anything. A job that "just runs as the service" with full access is how a background export ends up containing two companies' data. See [the job worker](info:job-worker) for the worker itself.

**Search indexes.** A search engine or vector index has no RLS. Store `tenant_id` on every document and apply it as a filter *inside* the query, before ranking and before the top-k cut, not on the results afterward. Filtering after top-k returns too few results, or none, and filtering in application code after the search is one forgotten line away from a leak. For large tenants, a separate index (or partition) per tenant is simpler and makes deletion easy. [Retrieval access control](info:retrieval-access-control) builds this, including per-user permissions inside a tenant.

**Retrieval for AI features.** [RAG](https://balaji1202.github.io/aiengineering.info/rag.html) is search whose results go into a prompt, so the same rule applies with higher stakes: a chunk from another tenant that reaches the model can come back out in an answer. Filter by tenant in the retrieval query. And watch the caches around the model: a cached answer, a cached embedding of a document, or a shared prompt prefix must never be reused across tenants.

**Files and object storage.** Prefix object keys with the tenant (`tenants/{id}/exports/...`), and generate download URLs only after checking that the object's tenant matches the caller's.

**Logs and traces.** These are shared by design, which is fine, but include `tenant_id` as a field. You'll need it to answer "which tenants did this bug affect?"

## Agent tools run as the tenant

An AI agent picks tools and fills in their arguments. If a tool takes `tenantId` as an argument, the model can fill in any tenant it likes, and a [prompt injection](https://balaji1202.github.io/aiengineering.info/prompt-injection.html) in a customer's document can ask it to. The rule from [least privilege](https://balaji1202.github.io/aiengineering.info/least-privilege.html) becomes concrete: **the tenant comes from the run, never from the model.**

```java
record RunContext(UUID tenantId, String userId) {}   // set by the server when the run starts

record SearchTicketsArgs(String query, int limit) {}  // what the model may choose

List<Ticket> searchTickets(RunContext ctx, SearchTicketsArgs args) {
    return db.inTenant(ctx.tenantId(), c -> ticketRepo.search(c, args.query(), args.limit()));
}
```

The tool's schema has no tenant field, so the model can't even express "search Globex". The harness passes the run's context in, and the database policy enforces it a second time. The same applies to tools that call a customer's SaaS account: they use *this* tenant's stored token ([next article](info:saas-oauth-tokens)), looked up by the run's tenant id. See [tool design](https://balaji1202.github.io/aiengineering.info/tool-design.html) for the rest of what makes a good tool.

```warn header="Ids in arguments"
Even without a tenant argument, a tool like `getTicket(ticketId)` takes an id the model chose. Look it up *within* the tenant (RLS does this for you), never with a query that trusts the id alone. A guessed or injected id from another tenant must look exactly like an id that doesn't exist.
```

## Noisy neighbors

Isolation is also about performance. In shared infrastructure, one tenant's big import, runaway report or agent stuck in a loop slows everyone. That tenant is a **noisy neighbor**.

The defenses, from cheapest:

- **Per-tenant limits at the edge.** Requests per second, concurrent requests and AI token budgets per tenant ([rate limiting](info:rate-limiting)), so one tenant's spike is rejected rather than absorbed by everyone.
- **Per-tenant fairness in queues.** A single FIFO queue lets one tenant's 100,000 jobs delay everyone else's 10. Schedule across tenants (round-robin, or a cap on concurrent jobs per tenant). [External rate limits](info:external-rate-limits) builds a fair scheduler.
- **Bounded queries.** A `statement_timeout` on the app role, and [pagination](https://balaji1202.github.io/java.info/pagination.html) everywhere, so no request can scan a large tenant's whole history.
- **Measure per tenant.** Latency, errors and database time tagged by `tenant_id`, so "the app is slow" becomes "the app is slow for Initech, since their import started".
- **Move the big ones.** When a tenant is consistently a large share of the load, move it to its own database or cell. That's where the mixed model from the start of this article comes from.

## Summary

- A tenant is a customer company. Isolation must hold in every layer, not only in the database.
- Shared tables with `tenant_id` are cheapest; schema per tenant and database per tenant trade cost and operations for stronger isolation. Mixing them, with big or regulated tenants on their own database, is common.
- Postgres RLS adds the tenant condition to every query. Key it on a transaction-local setting (`set_config(..., true)`), use `current_setting(..., true)` with `NULLIF` so a missing tenant sees nothing, and connect as a role that isn't the table owner or a superuser.
- Put the tenant in every cache key, message, search document and object key, and filter search by tenant inside the query.
- Agent tools take the tenant from the run's context, never from model-chosen arguments.
- Noisy neighbors need per-tenant limits, fair scheduling and per-tenant metrics; the biggest tenants eventually get their own infrastructure.
