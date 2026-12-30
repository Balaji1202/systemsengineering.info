1. The fields, as in the Raft paper (section 7): `term` and `leaderId`, like every leader message; `lastIncludedIndex` and `lastIncludedTerm`, the last entry the snapshot replaces; and the snapshot `data`. For large snapshots, the paper adds `offset` and `done`, so the data comes in chunks.

2. The follower first checks the term, as always: a message from an older term is rejected. Then:

   ```
   if my log has an entry at lastIncludedIndex with term lastIncludedTerm:
       keep the entries after it, discard the ones up to it
       (the snapshot covers a prefix of what I already have; a delayed or
        duplicated InstallSnapshot must not delete newer entries)
   else:
       discard my whole log
       (it's behind, or it conflicts with the leader's committed history)
   load the snapshot into the state machine
   commitIndex = max(commitIndex, lastIncludedIndex)
   lastApplied = lastIncludedIndex
   ```

   The first case is the same lesson as the stale duplicate in [log replication](info:log-replication): never truncate entries a message doesn't conflict with.

3. Write the snapshot to a temporary file, flush it, and rename it into place. Only then record the new snapshot index and term (with the same atomic-rename technique) and truncate the log. A crash before the rename leaves the old snapshot and the old log, which is still valid; a crash after leaves the new snapshot plus some log entries it already covers, which recovery skips. The reverse order (truncate the log first) could leave a node with neither the entries nor the snapshot.

4. In chunks, each acknowledged before the next (or with a window of a few chunks), so a slow follower doesn't block heartbeats and a broken connection resumes from the last offset rather than from zero. Real systems often stream it on a separate connection and limit its bandwidth, so catching up one follower doesn't starve replication to the others. The follower keeps the partial file aside and only installs it when the last chunk has arrived and its checksum matches.
