importance: 5

---

# Sync permissions

Add an `allowed_groups text[]` column to both `documents` and `chunks`, defaulting to `'{everyone}'`. The source system gives you the current groups of every document; load them into a table:

```sql
CREATE TEMP TABLE source_acl (id text PRIMARY KEY, allowed_groups text[] NOT NULL);
```

Write the SQL the pipeline runs on every pass to bring `documents` and `chunks` in line with `source_acl`, without touching embeddings. It should update only documents whose groups actually changed, update both tables atomically, and do nothing on a second run.

Test it by moving `doc-7` to `'{hr}'`.
