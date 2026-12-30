**`fsync = off`**: Postgres stops forcing anything to disk. After an operating-system crash or power loss, the WAL and data files may be missing writes in any order, and the database can be **corrupted**: not just missing recent work, but internally inconsistent, possibly unable to start. Recovery means restoring from a backup. Not acceptable for either database. It's only for throwaway test instances that you can recreate from scratch.

**`synchronous_commit = off`**: `COMMIT` returns before the WAL is flushed. A crash can lose the transactions committed in roughly the last few hundred milliseconds (by default up to three times `wal_writer_delay`, which is 200 ms). The database stays consistent: those transactions are simply gone, all or nothing.

- (a) Orders and payments: no. The service told a customer "order placed" or "payment captured"; losing that silently is a correctness bug, and the customer may already have been charged by the payment provider.
- (b) Analytics events: often yes. Losing a fraction of a second of page views after a rare crash is usually fine, and asynchronous commit can make small, frequent commits much cheaper.

`synchronous_commit` can be set per transaction or per role, so the analytics writer can use `SET synchronous_commit = off` while everything else keeps the safe default. In [Crash safety](info:crash-safety) you'll measure exactly this: with asynchronous commit, acknowledged transfers disappear after a crash.

Before changing either setting, find out *why* commits are slow. Often the fix is fewer, larger transactions (batching), not weaker durability.
