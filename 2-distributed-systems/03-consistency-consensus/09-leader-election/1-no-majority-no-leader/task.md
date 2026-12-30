importance: 4

---

# No majority, no progress

Write `SplitTests` with two scenarios on a five-node cluster:

1. Elect a leader and commit one write. Then split the network into groups of 2, 2 and 1, submit a write, and run for a few seconds. Does any group commit? What happens to the terms?
2. Elect a leader, commit one write, then cut the **leader alone** off from the other four. Propose a write on the old leader and run for 2 seconds. Does it still believe it's the leader? Does it commit?

Use `submitAndWait` and `propose`/`status` from [log replication](info:log-replication).
