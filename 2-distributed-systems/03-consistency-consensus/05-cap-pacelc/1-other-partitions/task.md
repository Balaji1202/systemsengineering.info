importance: 4

---

# Other partitions

The same five-node, majority-quorum cluster. For each partition, say which group (if any) can commit writes, and what the nodes in the other groups do.

1. The leader is with two followers; the other two followers are cut off together.
2. The network splits into three groups of sizes 2, 2 and 1.
3. Only one link breaks: the leader can't reach follower 4, and everyone else can talk normally.
