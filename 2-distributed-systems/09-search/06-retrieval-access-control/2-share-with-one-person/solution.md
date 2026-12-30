```sql
ALTER TABLE kb_chunks ADD COLUMN allowed_users text[] NOT NULL DEFAULT '{}';
INSERT INTO kb_chunks (tenant_id, allowed_groups, allowed_users, body, embedding)
VALUES (1, '{}', '{u-42}', 'Offer letter for user 42.', '[0.1, 0.8, 0.1]');

DROP POLICY tenant_and_groups ON kb_chunks;
CREATE POLICY tenant_groups_users ON kb_chunks FOR SELECT TO retrieval_app
USING (
    tenant_id = nullif(current_setting('app.tenant_id', true), '')::int
    AND (allowed_groups && string_to_array(nullif(current_setting('app.groups', true), ''), ',')
         OR nullif(current_setting('app.user_id', true), '') = ANY (allowed_users))
);
```

Drop and create in one transaction if the table is live, so there is no moment without a policy. (With RLS enabled and no policy, the role would see nothing, which is safe but is an outage.)

As `u-42`:

```sql
BEGIN;
SET LOCAL ROLE retrieval_app;
SELECT set_config('app.tenant_id', '1', true), set_config('app.groups', 'everyone', true),
       set_config('app.user_id', 'u-42', true);
SELECT body FROM kb_chunks ORDER BY embedding <-> '[0.1, 0.9, 0.0]';
COMMIT;
```

```
               body
----------------------------------
 Offer letter for user 42.
 Larkspur refund policy: 30 days.
(2 rows)
```

As `u-7`, or with `app.user_id` not set at all, only the refund policy comes back:

```
               body
----------------------------------
 Larkspur refund policy: 30 days.
(1 row)
```

With no user set, `nullif(current_setting('app.user_id', true), '')` is null, and `null = ANY (...)` is null, never true, so user shares are denied.

The tenant check stays outside the `OR`. If it were `tenant_id = ... AND groups overlap OR user listed`, operator precedence would make a user share match across tenants. Add a two-user test case for exactly this: a user of tenant 2 whose id happens to be `u-42` must not see the offer letter.

For sharing models richer than groups and individual users (folders, inheritance, link sharing), arrays on every chunk get hard to keep in sync. A permission table joined in the policy, or a dedicated authorization service that returns the documents a user may read, is the usual next step.
