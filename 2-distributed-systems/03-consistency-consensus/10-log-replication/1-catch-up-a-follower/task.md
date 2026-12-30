importance: 4

---

# Catch up a follower

Write `CatchUp.java`: in a five-node cluster, commit 20 writes, crash one follower, commit 100 more, then restart it. Print the follower's and the leader's last index before the restart, how long the follower takes to apply everything the leader has applied, and whether their state machines end up identical.

Before running it, predict: will the leader need the conflict hint here? Why or why not?
