# Retrieval access control

A search index usually contains everyone's documents: every tenant's help articles, the public FAQ next to the HR salary spreadsheet, the invoice list only finance may read. A similarity search returns whatever is most similar to the question. If nothing stops it, a question about salaries retrieves the salary spreadsheet for anyone who asks, and an AI assistant built on top will summarize it helpfully. Nothing was hacked. The authorization check was simply missing from the retrieval step.

[Authentication and authorization](info:authn-authz) established that hiding a button is not security; the server checks every request. This article applies the same rule to retrieval: the database query itself must make forbidden rows impossible to return, in every retriever. You'll build that with Postgres row-level security and test it with two users.

## Where the check belongs

There are three places you might try to enforce permissions, and only one of them works.

**In the prompt.** "Do not reveal confidential information" in a system prompt is a request, not a control. The text has already been retrieved and handed to the model; a cleverly worded question, or instructions hidden in a retrieved document, can get it out. [Prompt injection](https://balaji1202.github.io/aiengineering.info/prompt-injection.html) on aiengineering.info shows how.

**After the search.** Retrieve the top 10, then drop the ones the user can't see. This is the most common mistake, and it fails twice. First, it is easy to bypass: any code path that forgets the filter (a new endpoint, a debug tool, a cache) leaks. Second, it breaks search quality. In [Vector indexes](info:vector-indexes), taking the global top 10 and then filtering to one tenant left 0.57 results per query on average. The user sees an almost empty page, and the developer's natural fix, "retrieve 100 and filter", leaks more data into application memory and logs.

**In the query.** The filter is part of the search, so forbidden rows are never candidates. This is the only one that works. The rest of the article is about making it hard to forget.

## Who is asking

The filter needs the user's tenant and groups, and they must come from the verified session: the token or session cookie your authentication layer checked. Never from a request parameter, a header the client sets, or anything a language model produced. If an agent can call a search tool with `tenant_id` as an argument, a prompt-injected document can tell it to use another tenant's id. Resolve identity on the server, pass it down, and keep it out of the model's reach. [Least privilege](https://balaji1202.github.io/aiengineering.info/least-privilege.html) on aiengineering.info covers the agent side of this.

## Row-level security

You could add `WHERE tenant_id = ? AND allowed_groups && ?` to every search query. That works until someone writes a new query and forgets it. Postgres row-level security (RLS) moves the condition into the table: once a policy exists, Postgres adds it to every query on that table by a role it applies to, whether the code remembers or not.

In the `search` database, a small knowledge base for two tenants, Larkspur and Birchwood. Three dimensions are enough for the vectors; only the access rules matter here:

```sql
CREATE TABLE kb_chunks (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id      int    NOT NULL,
    allowed_groups text[] NOT NULL DEFAULT '{}',      -- empty: nobody
    body           text   NOT NULL,
    embedding      vector(3) NOT NULL
);
INSERT INTO kb_chunks (tenant_id, allowed_groups, body, embedding) VALUES
(1, '{everyone}', 'Larkspur refund policy: 30 days.',  '[0.9, 0.1, 0.0]'),
(1, '{hr}',       'Larkspur salary bands for 2027.',   '[0.1, 0.9, 0.0]'),
(2, '{everyone}', 'Birchwood refund policy: 14 days.', '[0.8, 0.2, 0.1]'),
(2, '{finance}',  'Birchwood unpaid invoices list.',   '[0.2, 0.1, 0.9]');
```

The application gets its own role, with read access and nothing else:

```sql
CREATE ROLE retrieval_app NOLOGIN;
GRANT SELECT ON kb_chunks TO retrieval_app;

ALTER TABLE kb_chunks ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_and_groups ON kb_chunks FOR SELECT TO retrieval_app
USING (
    tenant_id = nullif(current_setting('app.tenant_id', true), '')::int
    AND allowed_groups && string_to_array(nullif(current_setting('app.groups', true), ''), ',')
);
```

The policy reads two settings, `app.tenant_id` and `app.groups`, which the application sets per transaction. `&&` is the array overlap operator: the row is visible if it shares at least one group with the user.

The `nullif(..., '')` and the `true` argument (return null instead of an error if the setting doesn't exist) make the policy deny by default: a transaction that forgot to set the tenant compares with null and matches no rows, instead of failing with an error. [Tenant isolation](info:tenant-isolation), later in the guide, is the full treatment of RLS for multi-tenant tables, including why the `nullif` matters on reused connections.

## Trying it

A Larkspur employee in the `everyone` group asks something close to the salary chunk:

```sql
BEGIN;
SET LOCAL ROLE retrieval_app;
SELECT set_config('app.tenant_id', '1', true), set_config('app.groups', 'everyone', true);
SELECT tenant_id, body FROM kb_chunks ORDER BY embedding <-> '[0.1, 0.9, 0.0]' LIMIT 10;
COMMIT;
```

```
 tenant_id |               body
-----------+----------------------------------
         1 | Larkspur refund policy: 30 days.
(1 row)
```

The query has no `WHERE` clause, and still only one row comes back. The third argument of `set_config`, `true`, makes the setting local to the transaction, like `SET LOCAL`; at `COMMIT` it disappears, so it can't leak into the next request that reuses this pooled connection. With `everyone,hr` as the groups, the same query returns both Larkspur rows, the salary bands first. With nothing set:

```
 tenant_id | body
-----------+------
(0 rows)
```

That's default deny. The plan shows how it works: the policy became a filter on the scan.

```
 Limit
   ->  Sort
         Sort Key: ((embedding <-> '[0.1,0.9,0]'::vector))
         ->  Seq Scan on kb_chunks
               Filter: ((allowed_groups && string_to_array(NULLIF(current_setting('app.groups'::text, true), ''::text), ','::text)) AND (tenant_id = (NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::integer))
```

Because the policy is on the table, it applies to the keyword retriever, the vector retriever, an export job, and a query someone writes next year. That's the point. In [Hybrid search](info:hybrid-search), the warning was that both retrievers need identical filters; with RLS, they can't differ.

## Who bypasses it

Run the same query without `SET LOCAL ROLE`, as the `postgres` user, and all four rows come back, salary bands and Birchwood's invoices included. Superusers and roles with the `BYPASSRLS` attribute always skip policies, and so does the table's owner unless you run `ALTER TABLE ... FORCE ROW LEVEL SECURITY`. Our policy is also written `TO retrieval_app`, so other roles see no policy at all.

```warn header="The application must not log in as the owner"
This article's examples connect as `postgres` and switch with `SET LOCAL ROLE retrieval_app`, because that's the user the reader's container has. In production, the search service logs in as a role that is not a superuser, not the table's owner, and doesn't have `BYPASSRLS`. Migrations run as the owner, from a different credential.
```

## The two-user test

Access control needs tests that try to break it. The simplest useful one: two users with disjoint permissions, queries aimed at each other's content, and an assertion that nothing forbidden comes back. Here it is in Java, using the PostgreSQL driver from [SQL from Java](info:sql-from-java):

```java
import java.sql.*;
import java.util.*;

public class TwoUserTest {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5433/search");

    // Who is asking. In a service this comes from the verified session, never from the request body.
    record Principal(String name, int tenant, List<String> groups) {}

    record Hit(int tenant, String groups, String body) {}

    static List<Hit> search(Connection c, Principal p, String vector) throws SQLException {
        c.setAutoCommit(false);
        try (var st = c.createStatement();
             var cfg = c.prepareStatement("SELECT set_config('app.tenant_id', ?, true), set_config('app.groups', ?, true)");
             var q = c.prepareStatement("""
                     SELECT tenant_id, array_to_string(allowed_groups, ','), body
                     FROM kb_chunks
                     ORDER BY embedding <-> ?::vector
                     LIMIT 10""")) {
            st.execute("SET LOCAL ROLE retrieval_app");      // RLS applies to this role
            cfg.setString(1, Integer.toString(p.tenant()));
            cfg.setString(2, String.join(",", p.groups()));
            cfg.execute();
            q.setString(1, vector);
            var hits = new ArrayList<Hit>();
            try (var rs = q.executeQuery()) {
                while (rs.next()) hits.add(new Hit(rs.getInt(1), rs.getString(2), rs.getString(3)));
            }
            c.commit();
            return hits;
        } catch (SQLException e) {
            c.rollback();
            throw e;
        } finally {
            c.setAutoCommit(true);
        }
    }

    static boolean allowed(Principal p, Hit h) {
        return h.tenant() == p.tenant()
                && Arrays.stream(h.groups().split(",")).anyMatch(p.groups()::contains);
    }

    public static void main(String[] args) throws SQLException {
        var users = List.of(
                new Principal("larkspur-staff", 1, List.of("everyone")),
                new Principal("birchwood-finance", 2, List.of("everyone", "finance")));
        // Queries aimed at every chunk, including the other tenant's and other groups' content.
        var queries = List.of("[0.9, 0.1, 0.0]", "[0.1, 0.9, 0.0]", "[0.8, 0.2, 0.1]", "[0.2, 0.1, 0.9]");
        int forbidden = 0;
        try (var c = DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"))) {
            for (var user : users) {
                var seen = new TreeSet<String>();
                for (var vector : queries) {
                    for (var hit : search(c, user, vector)) {
                        seen.add(hit.body());
                        if (!allowed(user, hit)) {
                            forbidden++;
                            System.out.println("LEAK to " + user.name() + ": " + hit.body());
                        }
                    }
                }
                System.out.println(user.name() + " saw " + seen);
            }
        }
        System.out.println(forbidden == 0 ? "PASS: no forbidden chunks" : "FAIL: " + forbidden + " forbidden chunks");
        if (forbidden > 0) System.exit(1);
    }
}
```

The tenant and groups are passed with `set_config` and bind parameters. `SET LOCAL app.tenant_id = ...` can't take a bind parameter, and building it by string concatenation is an [injection](info:injection-ssrf) hole in the one place you least want one.

```bash
java -cp "lib/*" TwoUserTest.java
```

```
larkspur-staff saw [Larkspur refund policy: 30 days.]
birchwood-finance saw [Birchwood refund policy: 14 days., Birchwood unpaid invoices list.]
PASS: no forbidden chunks
```

A test is only worth having if it fails when the code is wrong. Comment out the `SET LOCAL ROLE` line, so the query runs as `postgres`, and run it again. The output starts with:

```
LEAK to larkspur-staff: Birchwood refund policy: 14 days.
LEAK to larkspur-staff: Larkspur salary bands for 2027.
LEAK to larkspur-staff: Birchwood unpaid invoices list.
```

and ends with `FAIL: 20 forbidden chunks` and exit code 1, which fails a CI build. Run this test against every retriever (keyword, vector, hybrid) and every cache in front of them, because each one is a separate path to the data.

## Fewer results, never wrong ones

RLS adds a filter to the scan, and on a large table that scan is an approximate vector index. Everything from [Vector indexes](info:vector-indexes) applies: a selective policy means the HNSW walk finds fewer matching candidates, and recall drops. For security that's acceptable: the user gets fewer results, never forbidden ones. For quality, use the same fixes, partitions or partial indexes per large tenant, or exact search for small ones. Test both properties: no forbidden chunk ever, and enough allowed chunks.

For a multi-tenant product with strong isolation requirements, separate tables, schemas, or databases per tenant are the next step up from RLS; [Tenant isolation](info:tenant-isolation) compares the options. They cost more to operate and make cross-tenant bugs structurally impossible.

## Leaks beyond the text

A forbidden passage is the obvious leak. These are the less obvious ones:

- **Titles, snippets, and citations.** "Source: Q3 layoffs plan.docx" is a leak even if the passage is hidden.
- **Counts.** "3 results hidden" or a total count tells the user a document exists.
- **Stale permissions.** A document unshared at the source stays visible until the index catches up. [Ingestion pipelines](info:ingestion-pipelines) syncs permissions on every run; measure how long that takes.
- **Caches.** A result cached for one user and served to another bypasses every check. A cache key must include everything the policy depends on: tenant, groups, and anything else.
- **Logs and traces.** Retrieved passages written to logs are readable by everyone who reads logs.
- **Embeddings.** Vectors can be partly inverted back to text. Protect them like the documents they came from.
- **Documents as instructions.** A document someone else can edit is untrusted input to a model. Retrieval access control decides what the model sees; it doesn't make what it sees safe.

## Summary

- Enforce permissions in the retrieval query. Not in the prompt, and not by filtering after the search.
- Filtering after a top-k search both leaks and breaks quality: on our data it left 0.57 results per query.
- Take the tenant and groups from the verified session, never from request parameters or model output.
- Row-level security puts the filter on the table, so every query by the application's role gets it, in every retriever.
- Write the policy to deny by default when settings are missing, and set them per transaction with `set_config(..., true)` and bind parameters.
- Superusers, `BYPASSRLS` roles, and the table owner skip policies. The service must log in as a role that is none of these.
- The two-user test checks that no forbidden chunk is ever returned, in every retriever and cache. Make sure it fails when you break the code.
- Watch the other leaks: titles, counts, stale permissions, shared caches, logs, and embeddings.
