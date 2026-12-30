```java
/** Partitions where no group, or only the leader's side, has a majority. */
public class SplitTests {
    public static void main(String[] args) {
        threeWaySplit();
        leaderInMinority();
    }

    static void threeWaySplit() {
        Cluster c = new Cluster(5, 5);
        c.waitForLeader(3000);
        c.submitAndWait("before-split", 1000);
        int before = c.leader().commitIndex;
        c.net.partition(new int[]{0, 1}, new int[]{2, 3}, new int[]{4});
        Cluster.Result r = c.submitAndWait("split-write", 2000);
        c.sim.runFor(2000);
        int maxCommit = 0;
        for (Node node : c.nodes) maxCommit = Math.max(maxCommit, node.commitIndex);
        System.out.println("2-2-1 split: write outcome " + r.outcome() + "; highest commitIndex " + before
                + " -> " + maxCommit + "; highest term " + c.highestTerm());
    }

    static void leaderInMinority() {
        Cluster c = new Cluster(5, 6);
        c.waitForLeader(3000);
        c.submitAndWait("before", 1000);
        Node old = c.leader();
        int[] others = new int[4];
        for (int i = 0, k = 0; i < 5; i++) if (i != old.id) others[k++] = i;
        c.net.partition(new int[]{old.id}, others);          // the leader alone
        int index = old.propose("alone");
        int term = old.currentTerm;
        long sentBefore = c.net.sent;
        c.sim.runFor(2000);
        System.out.println("isolated leader: still thinks it leads " + (old.role == Role.LEADER)
                + ", kept sending (" + (c.net.sent - sentBefore) + " messages), committed 'alone' "
                + (old.status(index, term) == 1) + ", commitIndex " + old.commitIndex);
    }
}
```

```
2-2-1 split: write outcome UNKNOWN; highest commitIndex 2 -> 2; highest term 27
isolated leader: still thinks it leads true, kept sending (419 messages), committed 'alone' false, commitIndex 2
```

1. **Nobody commits.** The highest commit index anywhere stays at 2 (the no-op and the first write). The client gets `UNKNOWN`: the old leader appended the entry but could never confirm it. Meanwhile the terms race upward to 27: in every group, nodes time out, stand for election, fail to reach 3 votes, and try again.
2. **The isolated leader still believes it leads.** Nothing tells it otherwise: no message with a higher term can reach it. It keeps sending heartbeats into the void (419 messages in 2 seconds), appends the write to its own log, and never commits it, because it can't count a majority of acknowledgements. Its belief is harmless, because commit requires a majority, and the other four will soon elect a new leader in a higher term.

That second scenario is also why a leader must not answer reads from its local state without confirming it's still the leader (see [consistency models](info:consistency-models)): in this situation it would serve stale data indefinitely.
