**One namespace for the folder.** The shared folder is its own namespace, owned by one metadata shard, with one change log. Each member's account *mounts* it: a row in a `mounts(user_id, namespace_id, path)` table says "Sales" appears at `/Sales` for this user. Permissions are checked per namespace (and per file, if the product supports finer sharing). Commits in the folder are single-shard transactions, exactly as for personal files.

A device now syncs several namespaces: its user's own, plus every shared folder mounted. It keeps one cursor per namespace.

**Load from one edit.**

- **Write side:** one commit on one shard. Nothing special.
- **Notification fan-out:** up to 1,000 users × 2.5 devices = about 2,500 devices waiting on this namespace. The notifier must wake all of them. If each device holds a long poll per namespace, that's 2,500 connections to answer, which a notifier keyed by namespace handles fine.
- **Read side:** 2,500 devices list changes since their cursors (2,500 small queries to one shard) and download the new chunks (2,500 × the edit size from the object store, which scales; put a CDN or cache in front for large popular files).

**Where it hurts.**

- **A hot shard.** A very busy shared namespace sends all its writes and all those change-log reads to one shard. Serve change-log reads from replicas (devices tolerate a second of lag, since their cursor tells them exactly where they are) and keep the shard's other tenants small.
- **Thundering herd.** 2,500 devices reacting to the same notification at the same instant. Add a little random delay before devices fetch, or coalesce notifications ("several changes") over a second or two, so a burst of 50 edits doesn't cause 50 × 2,500 fetches.
- **Conflicts.** More people editing the same files means more conflicted copies. That's a product signal to offer real-time collaborative editing for documents, a different design.
- **Removing someone.** Revoking access must take effect on the next request: check permissions on the change-log read and on signed-URL issuance, and expire signed URLs quickly.
