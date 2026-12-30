**B-tree:**

1. Append a log record describing the change: in the OS cache after `write`.
2. Flush the log (`fsync`): **durable**.
3. Modify the page in the buffer cache: in memory only.
4. Later (at a checkpoint), write the page back: durable, and the log up to here can be recycled.

**LSM-tree:**

1. Append the record to the WAL: in the OS cache.
2. Flush the WAL: **durable**.
3. Insert into the memtable: in memory only.
4. Later, flush the memtable as an SSTable (written, flushed, then renamed into place): durable as a table, and the WAL can be deleted.
5. Later still, compaction merges it into a bigger table.

In both, it's safe to acknowledge **after step 2**. If the client is told "saved" after step 1 or 3, a crash loses the write: after step 3 the change exists only in memory; after step 1 it's in the OS cache, which a process crash keeps but a power cut or kernel crash loses. Recovery replays the log, so everything flushed in step 2 comes back. Everything else depends on the later steps having happened.
