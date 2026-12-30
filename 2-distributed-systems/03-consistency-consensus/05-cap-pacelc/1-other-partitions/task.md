importance: 4

---

# Other partitions

The same five-node, majority-quorum cluster. For each partition, say which group (if any) can commit writes, and what the nodes in the other groups do.

Use what the partition example in the article showed: a group with a majority (3 of 5) can elect a leader and commit; a follower that stops hearing from the leader starts an election, which needs a majority of votes to win, and an election raises the term.

1. The leader is with two followers; the other two followers are cut off together.
2. The network splits into three groups of sizes 2, 2 and 1.
3. Only one link breaks: the leader can't reach follower 4, and everyone else can talk normally.
