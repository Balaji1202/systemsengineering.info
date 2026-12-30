Suppose the entry at index *i* on a follower is committed, and a leader sends a different entry (different term) at index *i*.

1. A committed entry is stored on a majority of nodes.
2. The leader won its election with votes from a majority. That majority overlaps the first one in at least one node, which had the committed entry.
3. That node voted only because the leader's log was at least as up to date as its own (the **election restriction**). Together with the commit rule (leaders commit only entries from their own term by counting, and earlier ones indirectly), this guarantees the **leader completeness** property: the leader's log already contains every committed entry, at the same index with the same term.
4. So the leader's entry at index *i* is the committed entry itself, and the follower's entry at *i* has the same term: there's no conflict, and nothing is deleted.

Therefore any entry a follower deletes was **never committed**. It came from a leader that was deposed before a majority stored it, and no client was ever told it succeeded.

The argument depends on: majority quorums overlapping, the election restriction, the current-term commit rule, and log matching (so that "same index and term" really means "same entry and same history"). Remove any one and the deletion can destroy acknowledged data; [Raft safety](info:raft-safety) removes some of them and watches it happen.
