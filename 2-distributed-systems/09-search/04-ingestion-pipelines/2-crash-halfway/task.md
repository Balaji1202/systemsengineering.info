importance: 4

---

# A crash halfway

The pipeline process is killed during a run, in each of these places:

1. While embedding the chunks of `doc-12`, after 5 of its 20 embedding calls.
2. Between `c.commit()` for `doc-12` and the start of `doc-13`.
3. Just before the final `DELETE FROM documents WHERE NOT (id = ANY (?))`.

For each, describe what the tables contain and what happens on the next run. Then point out the one thing the design wastes after a crash, and change the schema to avoid it.
