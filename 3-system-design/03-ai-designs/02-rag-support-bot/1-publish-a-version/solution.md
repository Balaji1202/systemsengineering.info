Write the new chunks first, then flip the version, in one transaction. The `current_version < 3` condition makes a late, older event a no-op: it can insert its chunks, but it can't move the pointer backward.

```sql
BEGIN;
INSERT INTO chunks (article_id, version, ordinal, body) VALUES
  ('returns-window', 3, 0, 'You can return most items within 60 days of delivery.'),
  ('returns-window', 3, 1, 'Final-sale items cannot be returned.');
UPDATE articles SET current_version = 3
WHERE id = 'returns-window' AND current_version < 3;
COMMIT;
```

If the `UPDATE` reports `UPDATE 0`, a newer version is already current, and the chunks just inserted are garbage for the cleanup to remove. (The primary key `(article_id, version, ordinal)` also makes a redelivered event fail instead of duplicating chunks; use `ON CONFLICT DO NOTHING` if you'd rather it be a quiet no-op.)

Strictly, the transaction isn't even needed for readers: since search joins on `current_version`, the version 3 chunks are invisible until the flip. The transaction keeps the worker's own state clean if it crashes halfway.

Cleanup, run later by a periodic job:

```sql
DELETE FROM chunks c
USING articles a
WHERE a.id = c.article_id AND c.version < a.current_version;
```

```
DELETE 2
   article_id   | version | ordinal |                         body
----------------+---------+---------+-------------------------------------------------------
 returns-window |       3 |       0 | You can return most items within 60 days of delivery.
 returns-window |       3 |       1 | Final-sale items cannot be returned.
```

In a real index, unchanged chunks don't need new embeddings: copy the embedding from the old version when the content hash is the same, and call the embedding model only for new or changed text.
