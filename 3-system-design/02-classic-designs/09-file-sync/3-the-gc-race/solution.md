**How data is lost.**

1. GC reads `ref_count = 0`, `zero_since` older than 30 days, and decides to delete.
2. The device calls `check`. The chunk still exists in the object store, so it's not in `missing`, and the client skips uploading it.
3. The device commits; the commit increments `ref_count` to 1.
4. GC deletes the chunk bytes.

The new file version references a chunk that no longer exists. Every download of it fails, and the user's original copy may already be gone from their device. Deduplication made a "garbage" chunk live again, and nothing told the collector.

**Fix: make the decision and the deletion agree, with a database transaction as the referee.**

- Add a `state` column to `chunk_refs` (`live` or `deleting`). The collector **claims** the chunk in a transaction that only succeeds if it's still dead, and marks it so nothing can revive it:

  ```sql
  UPDATE chunk_refs SET state = 'deleting'
  WHERE chunk_hash = :h AND ref_count = 0
    AND zero_since < now() - interval '30 days' AND state = 'live';
  ```

  Only if that updated one row does it delete the bytes.
- `check` and `commit` treat a chunk in state `deleting` (or absent from `chunk_refs`) as **missing**: the client uploads it again. The commit increments `ref_count` with a condition `state = 'live'`, inside the same transaction that writes the version; if the chunk is being deleted, the commit asks for a re-upload instead.
- Because the chunk is content-addressed, a re-upload writes the same bytes under the same name, so after GC finishes, the new upload makes it live again (state back to `live`).

Order matters: the commit's check-and-increment and the collector's claim both happen in the metadata database, so one of them wins cleanly. Checking the object store ("does the file exist?") can't arbitrate, because it's not transactional with the metadata.

And keep the belt and braces from the article: delete into a trash bucket first, and reconcile reference counts from the manifests periodically. A GC bug is the one failure in this design that can't be repaired afterwards.
