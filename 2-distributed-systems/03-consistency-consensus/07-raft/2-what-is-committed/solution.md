1. Count, for each index, how many nodes have it (S1 itself always counts):
   - index 5: S1, S2 → 2. Not a majority.
   - index 4: S1, S2, S3 → 3. A majority, **but** entry 4 is from term 2, not the current term 4. A leader doesn't commit an old-term entry by counting.

   So S1 can't advance its commit index on these numbers alone. Once S3 stores index 5 (term 4), index 5 is on a majority and is from the current term, and committing it commits 1 to 4 as well, by the log matching property.

2. Index 4 is on S1, S2 and S3, a majority, but it's from term 2. **Nothing new can be committed.** This is the situation from the paper's Figure 8: if S1 crashed now, a node with a log ending in an entry from term 3 could still win an election and overwrite index 4. S1 should do what every new Raft leader does: append a **no-op** entry in term 4 and replicate it. As soon as the no-op reaches a majority, it and everything before it are committed.
