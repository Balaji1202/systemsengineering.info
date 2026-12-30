**One namespace, one constraint.** Keep a single `links` table with `code` as the primary key. Both kinds of code are inserted the same way, so the database's uniqueness check is the one place that decides who owns a code.

Generated codes are always exactly 7 characters from `0-9A-Za-z`. Make the namespaces disjoint by rule: aliases must contain a hyphen or be a different length than 7, or simply reject any alias that matches `^[0-9A-Za-z]{7}$`. Otherwise a customer could claim `aZ3k9Qp` today, and the generator would produce it tomorrow and fail (harmlessly, thanks to the constraint, but it's cleaner to never collide).

**The race.** Both requests run:

```sql
INSERT INTO links (code, long_url, created_by)
VALUES ('spring-sale', $1, $2)
ON CONFLICT (code) DO NOTHING;
```

The database serializes the two inserts on the unique index. One inserts a row (row count 1) and gets `201`. The other sees row count 0 and gets `409 Conflict` with a message like "alias taken". No lock or "check then insert" in application code: a separate `SELECT` first would let both see "free" and is exactly the race the constraint prevents.

Two details:

- Normalize before inserting (lowercase, if aliases are case-insensitive), so `Spring-Sale` and `spring-sale` can't both exist.
- In a multi-region setup, aliases need a single authoritative region (or a globally consistent store), because two regions accepting writes independently could each grant the alias.

**New abuse.**

- **Squatting and impersonation:** someone claims `paypal-login` or a competitor's brand. Keep a reserved-word and brand list, and review reports.
- **Offensive aliases:** a word filter on creation.
- **Enumeration of human-readable names** is easy (`/sale`, `/promo`), so aliases are by nature guessable. Document that aliases are public; private links should use generated codes.
- Rate limit alias creation per account more strictly than generated codes, since each attempt probes the namespace.
