One statement: a data-modifying CTE updates the documents whose groups differ and returns them, and the outer `UPDATE` copies the new groups to their chunks. A single statement is atomic on its own.

```sql
ALTER TABLE documents ADD COLUMN allowed_groups text[] NOT NULL DEFAULT '{everyone}';
ALTER TABLE chunks    ADD COLUMN allowed_groups text[] NOT NULL DEFAULT '{everyone}';

WITH changed AS (
    UPDATE documents d SET allowed_groups = s.allowed_groups
    FROM source_acl s
    WHERE s.id = d.id AND d.allowed_groups IS DISTINCT FROM s.allowed_groups
    RETURNING d.id, d.allowed_groups
)
UPDATE chunks c SET allowed_groups = changed.allowed_groups
FROM changed WHERE c.doc_id = changed.id;
```

With `doc-7` moved to `'{hr}'` in `source_acl` (and the chunks from the fixed-window run, 7 per document):

```
UPDATE 7
```

```sql
SELECT doc_id, allowed_groups, count(*) FROM chunks
WHERE doc_id IN ('doc-7', 'doc-8') GROUP BY 1, 2 ORDER BY 1;
```

```
 doc_id | allowed_groups | count
--------+----------------+-------
 doc-7  | {hr}           |     7
 doc-8  | {everyone}     |     7
```

Running it again prints `UPDATE 0`: the `IS DISTINCT FROM` condition makes it idempotent and avoids rewriting rows (and creating dead tuples, as in [How Postgres stores data](info:postgres-storage)) when nothing changed.

Two more things a real pipeline needs:

- The content path must write `allowed_groups` too, when it inserts new chunks, from the same source data. Otherwise a document that changes content and permissions together could get new chunks with the default groups.
- Measure the delay between a permission change at the source and this update. If the sync runs hourly, a document can be visible to the wrong people for up to an hour. For sensitive changes, trigger the sync from a webhook rather than waiting for the next pass.
