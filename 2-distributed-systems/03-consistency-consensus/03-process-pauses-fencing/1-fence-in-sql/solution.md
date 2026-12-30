```sql
CREATE TABLE reports (
    id          text PRIMARY KEY,
    body        text NOT NULL,
    fence_token bigint NOT NULL
);
INSERT INTO reports VALUES ('daily-sales', '', 0);

-- B holds the newer lease (token 34) and writes first
UPDATE reports SET body = 'v2 from B', fence_token = 34
 WHERE id = 'daily-sales' AND fence_token <= 34;

-- A wakes up from its pause and writes with its old token 33
UPDATE reports SET body = 'v1 from A', fence_token = 33
 WHERE id = 'daily-sales' AND fence_token <= 33;

SELECT * FROM reports;
```

```
UPDATE 1
UPDATE 0
     id      |   body    | fence_token 
-------------+-----------+-------------
 daily-sales | v2 from B |          34
```

The check and the write are one statement, so nothing can slip between them. The worker learns it was fenced off from the **row count**: in JDBC, `executeUpdate()` returns 0. It should then stop working on the report and not retry, because someone with a newer lease owns it.

`<=` rather than `<` lets the same holder write several times with its own token. If each token may be used only once, use `<`.
