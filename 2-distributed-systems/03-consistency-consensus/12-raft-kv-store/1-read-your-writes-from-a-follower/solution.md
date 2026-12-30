```java
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/** Read your own writes from a follower: wait until it has applied at least up to your write. */
public class FollowerReads {
    public static void main(String[] args) {
        Cluster c = new Cluster(5, 2, KvStore::new);
        c.waitForLeader(3000);
        int stale = 0, reads = 0;
        List<Long> waits = new ArrayList<>();
        for (int i = 0; i < 200; i++) {
            c.submitAndWait("set cart:" + i + " " + i, 1000);
            int token = c.leader().lastApplied;              // our write is at or below this index
            for (Node follower : c.nodes) {
                if (follower == c.leader()) continue;
                long start = c.sim.now();
                c.sim.runUntil(() -> follower.lastApplied >= token, 500);
                waits.add(c.sim.now() - start);
                reads++;
                if (!String.valueOf(i).equals(((KvStore) follower.stateMachine).read("cart:" + i))) stale++;
            }
        }
        Collections.sort(waits);
        System.out.println(stale + " of " + reads + " follower reads stale; wait median "
                + waits.get(waits.size() / 2) + " ms, max " + waits.getLast() + " ms (simulated)");
    }
}
```

```
0 of 800 follower reads stale; wait median 0 ms, max 48 ms (simulated)
```

No stale reads. The waits are interesting: the first follower read after each write waits up to one heartbeat interval (50 ms) for the leader's next message, which carries the new commit index; by then the other followers have it too, so most reads don't wait at all.

Why is the leader's `lastApplied` a valid token? When the client hears "OK", the leader has applied our entry, so `lastApplied` is at or past our index. A follower that has applied that far has applied our write, whatever else happened in between.

This is read your writes, not linearizability: another client's write that finished a moment ago may still be invisible to us. It's the same trick as reading from a PostgreSQL replica once it has replayed past the commit position of your write ([read consistency](info:read-consistency)). A production version would make the follower wait with a timeout and fall back to the leader, and would ask the leader to send the commit index sooner rather than wait for the heartbeat.
