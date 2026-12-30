importance: 3

---

# Speed up the rename

In the article, the second `UPDATE` (renaming author 7 inside every comment) has to find the documents that contain a comment by author 7. Check its plan with `EXPLAIN`. How does Postgres find those documents?

Add an index that makes the `@>` containment check fast, and measure the update again (inside a transaction you roll back). What does the index cost?
