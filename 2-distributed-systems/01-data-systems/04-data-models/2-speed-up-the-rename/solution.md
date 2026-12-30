Without an index, the plan is a sequential scan: Postgres reads all 100,000 documents and tests `@>` on each.

A GIN index on the document supports containment queries:

```sql
CREATE INDEX posts_doc_gin ON posts_doc USING gin (doc jsonb_path_ops);

BEGIN;
UPDATE posts_doc d
SET doc = jsonb_set(d.doc, '{comments}', (
        SELECT jsonb_agg(CASE WHEN c @> '{"author": {"id": 7}}'
                              THEN jsonb_set(c, '{author,name}', '"Ada Lovelace"')
                              ELSE c END ORDER BY i)
        FROM jsonb_array_elements(d.doc->'comments') WITH ORDINALITY AS e(c, i)))
WHERE d.doc @> '{"comments": [{"author": {"id": 7}}]}';
ROLLBACK;
```

In a typical run the update dropped from about 50 ms to about 13 ms: Postgres now goes straight to the matching documents (474 in that run) instead of testing all 100,000.

The costs: the index takes space (38 MB here, more than half the size of the table), and every write to `posts_doc` must update it. GIN indexes over whole documents are large, because they index every path and value. And the update still rewrites those 474 documents, each in full, which is the real cost of the copies. The index makes *finding* them cheaper, not *changing* them.

`jsonb_path_ops` is smaller and faster than the default `jsonb_ops` operator class, but supports only containment (`@>`) and JSON path operators, not key-existence operators like `?`.
