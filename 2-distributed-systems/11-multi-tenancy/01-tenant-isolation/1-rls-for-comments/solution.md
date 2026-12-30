The trap is the foreign key. Constraint checks, including foreign keys, bypass RLS, so with a plain `REFERENCES tickets` the database checks only that ticket 3 exists *somewhere*. An Acme comment row (which passes the comments policy, because its `tenant_id` is Acme's) could then point at Globex's ticket. Whoever later joins comments to tickets gets a mess, and a feature that shows "comments on this ticket" without RLS on both tables would leak.

The fix is a **composite foreign key** that includes the tenant, so a comment can only reference a ticket of its own tenant:

```sql
ALTER TABLE tickets ADD UNIQUE (tenant_id, id);

CREATE TABLE ticket_comments (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id uuid   NOT NULL,
    ticket_id bigint NOT NULL,
    body      text   NOT NULL,
    FOREIGN KEY (tenant_id, ticket_id) REFERENCES tickets (tenant_id, id)
);

ALTER TABLE ticket_comments ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON ticket_comments
    USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid);
GRANT SELECT, INSERT, UPDATE, DELETE ON ticket_comments TO tenant_app;
```

Run the table changes as the owner (`postgres` in the demo), then the checks as `tenant_app`:

```sql
BEGIN;
SET LOCAL app.tenant_id = '11111111-1111-1111-1111-111111111111';
INSERT INTO ticket_comments (tenant_id, ticket_id, body)
VALUES ('11111111-1111-1111-1111-111111111111', 1, 'Reproduced on Chrome');
SELECT ticket_id, body FROM ticket_comments;
COMMIT;
```

```
 ticket_id |         body
-----------+----------------------
         1 | Reproduced on Chrome
(1 row)
```

```sql
BEGIN;
SET LOCAL app.tenant_id = '11111111-1111-1111-1111-111111111111';
INSERT INTO ticket_comments (tenant_id, ticket_id, body)
VALUES ('11111111-1111-1111-1111-111111111111', 3, 'Attached to Globex ticket');
ROLLBACK;
```

```
ERROR:  insert or update on table "ticket_comments" violates foreign key constraint "ticket_comments_tenant_id_ticket_id_fkey"
DETAIL:  Key is not present in table "tickets".
```

The pair (Acme, 3) doesn't exist, so the insert fails. Trying it with Globex's `tenant_id` instead fails the `WITH CHECK` of the comments policy. And as Globex:

```sql
BEGIN;
SET LOCAL app.tenant_id = '22222222-2222-2222-2222-222222222222';
SELECT count(*) FROM ticket_comments;
ROLLBACK;
```

```
 count
-------
     0
(1 row)
```

Carrying `tenant_id` on every child table, with composite keys, looks redundant. It's what makes the policy on each table simple and lets the database itself prevent cross-tenant references. It also makes moving one tenant's rows to its own database a matter of `WHERE tenant_id = ?` on every table.
