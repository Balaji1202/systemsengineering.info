Pre-vote is described in section 9.6 of Diego Ongaro's PhD thesis and implemented in etcd's raft library, among others.

1. A `PreVote` request with the same fields as `RequestVote`, but carrying the term the node **would** use (`currentTerm + 1`), and a matching reply. In Java, two more records implementing `Message`, and two more cases in `receive` (the sealed interface makes the compiler point at the `switch`).
2. On timeout, the node **doesn't** increment its term. It sends `PreVote(currentTerm + 1, id, lastIndex, lastTerm)` to everyone. Only if a majority answers yes does it start a real election: increment the term, vote for itself, send `RequestVote`.
3. A voter says yes if the candidate's log is at least as up to date as its own (the election restriction), **and** it hasn't heard from a current leader within the minimum election timeout. Answering changes nothing: the voter doesn't adopt the higher term and doesn't record a vote. That's what makes it safe to ask.
4. The isolated follower times out and sends pre-votes, which are lost in the partition. It gets no majority, so its term stays at 1, however long it's isolated. When the network heals, it may time out again and send a pre-vote, but the other four are hearing from their leader regularly and answer no. It then receives the leader's next heartbeat and simply catches up. The healthy leader is never disturbed.

The "heard from a leader recently" condition also helps with partial link failures, where one follower can't reach the leader but can reach everyone else.
