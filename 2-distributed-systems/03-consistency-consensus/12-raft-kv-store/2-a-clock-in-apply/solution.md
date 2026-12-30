```java
import java.util.Map;
import java.util.TreeMap;

/** A state machine that breaks the determinism rule: it reads the clock inside apply. */
public class ClockInApply {
    static final class StampingStore implements StateMachine {
        final Map<String, String> data = new TreeMap<>();

        @Override
        public String apply(String command) {
            String key = command.split(" ")[1];
            data.put(key, Long.toString(System.nanoTime()));   // WRONG: differs on every replica
            return "ok";
        }
    }

    public static void main(String[] args) {
        Cluster c = new Cluster(3, 1, StampingStore::new);
        c.waitForLeader(3000);
        c.submitAndWait("stamp order:7", 1000);
        c.sim.runFor(200);
        for (Node node : c.nodes) {
            System.out.println("node " + node.id + ": " + ((StampingStore) node.stateMachine).data);
        }
        System.out.println("observer violations: " + c.observer.violations.size());
    }
}
```

A typical run (the numbers differ every time):

```
node 0: {order:7=102661762784250}
node 1: {order:7=102661763219583}
node 2: {order:7=102661763233333}
observer violations: 0
```

The three replicas disagree, from the very first command. In a real cluster with real clocks the differences would be milliseconds or seconds instead of microseconds, but the effect is the same.

The observer saw nothing wrong because nothing it checks was violated: every node applied the same entry (`1/stamp order:7`) at the same index. Raft guarantees the same **input** sequence; it can't guarantee the same **outputs** from a function that isn't a function. To catch this kind of bug you compare replica **states** (or hashes of them) after a run.

The fix: decide the value once, outside the state machine. The client or the leader reads the clock **before** proposing, and the command carries the value: `set order:7:stamped_at 2026-12-30T10:15:02.120Z`. Every replica then applies identical data. The same goes for random ids (generate the UUID before proposing) and anything fetched from another service.
