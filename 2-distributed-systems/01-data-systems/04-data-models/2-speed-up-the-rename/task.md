importance: 3

---

# Speed up the rename

In the article, the second `UPDATE` (renaming author 7 inside every comment) has to find the documents that contain a comment by author 7. Check its plan with `EXPLAIN`. How does Postgres find those documents?

Add an index that makes the `@>` containment check fast, and measure the update again (inside a transaction you roll back). What does the index cost?

Hint: the B-tree indexes from [indexes](info:indexes) can't answer `@>`. Postgres has a second kind for values that contain many parts (arrays, `jsonb` documents): a **GIN** index ("generalized inverted index"), which maps each key and value inside a document to the rows that contain it. See [GIN indexes](https://www.postgresql.org/docs/18/gin.html) in the PostgreSQL manual.
