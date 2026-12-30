importance: 3

---

# Crash points

For each moment, say what's on disk if the machine **loses power** there, what recovery does, and whether any acknowledged write is lost. Assume `force` on every write.

1. After the WAL append, before `force`.
2. After `force`, before the memtable update.
3. Halfway through writing `table.tmp` during a flush.
4. After the rename to `000007.sst`, before the WAL is deleted.
5. During compaction, after the merged table is renamed, before the old tables are deleted.
