importance: 4

---

# Range scans

Add `scan(String from, String to)` to the engine: it returns all live keys in `[from, to)` with their newest values, in order. It must see overwrites in newer tables, honor tombstones, and include keys still in the memtable.

Use the sparse index so each table is read from the block that could contain `from`, not from the start.
