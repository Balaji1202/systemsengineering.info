```java
import java.util.List;

/** A follower misses 100 writes while crashed, then catches up. */
public class CatchUp {
    public static void main(String[] args) {
        Cluster c = new Cluster(5, 21);
        c.waitForLeader(3000);
        for (int i = 0; i < 20; i++) c.submitAndWait("before-" + i, 1000);
        Node follower = c.nodes[(c.leader().id + 1) % 5];
        follower.crash();
        for (int i = 0; i < 100; i++) c.submitAndWait("during-" + i, 1000);
        System.out.println("crashed follower: last index " + follower.lastIndex()
                + ", leader: last index " + c.leader().lastIndex());
        long restartedAt = c.sim.now();
        follower.restart();
        boolean caughtUp = c.sim.runUntil(() -> follower.lastApplied == c.leader().lastApplied, 2000);
        List<String> mine = ((CommandList) follower.stateMachine).commands;
        List<String> leaders = ((CommandList) c.leader().stateMachine).commands;
        System.out.println("caught up: " + caughtUp + " after " + (c.sim.now() - restartedAt) + " ms; "
                + mine.size() + " commands, same as the leader: " + mine.equals(leaders));
    }
}
```

```
crashed follower: last index 21, leader: last index 121
caught up: true after 43 ms; 120 commands, same as the leader: true
```

The follower missed 100 entries and caught up in 43 ms of simulated time.

No conflict hint is needed, and it's worth seeing why. The leader didn't change. While the follower was down, the leader kept trying to send it entries from its `nextIndex`, which stayed where the follower had left off (index 22), because no reply ever advanced it. When the follower restarts, the very next `AppendEntries` passes the consistency check, and the 100 missing entries arrive in one batch. The restarted follower's commit index starts at 0, and it relearns the commit point from the same message, then replays all 120 commands into a fresh state machine.

Compare the article's repair benchmark, where the leader **changed**: a new leader starts every `nextIndex` just past its own log, far ahead of the lagging follower, and that's when the hint saves hundreds of round trips.
