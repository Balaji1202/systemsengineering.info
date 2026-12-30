```java
/** Runs the same scenario twice per seed and prints a fingerprint of each run. */
public class Determinism {
    static String fingerprint(long seed) {
        Cluster c = new Cluster(5, seed);
        c.waitForLeader(3000);
        for (int i = 0; i < 50; i++) c.submitAndWait("w" + i, 500);
        c.leader().crash();
        c.waitForLeader(3000);
        for (int i = 50; i < 100; i++) c.submitAndWait("w" + i, 500);
        return "leader " + c.leader().id + ", term " + c.leader().currentTerm + ", virtual time "
                + c.sim.now() + " ms, messages " + c.net.sent;
    }

    public static void main(String[] args) {
        for (long seed : new long[]{1, 1, 2, 2}) System.out.println("seed " + seed + ": " + fingerprint(seed));
    }
}
```

```
seed 1: leader 2, term 2, virtual time 774 ms, messages 986
seed 1: leader 2, term 2, virtual time 774 ms, messages 986
seed 2: leader 1, term 2, virtual time 754 ms, messages 1062
seed 2: leader 1, term 2, virtual time 754 ms, messages 1062
```

Identical, down to the message count. With the delay taken from `ThreadLocalRandom`, a typical run (yours will print different numbers, and so will your next run, which is the point):

```
seed 1: leader 3, term 2, virtual time 759 ms, messages 1126
seed 1: leader 2, term 2, virtual time 757 ms, messages 950
seed 2: leader 4, term 2, virtual time 767 ms, messages 1028
seed 2: leader 3, term 2, virtual time 762 ms, messages 1041
```

The same seed now gives different leaders and message counts. One unseeded source of randomness is enough: a different delay reorders two messages, a different node wins an election, and from there the runs diverge completely.

That would make a failing chaos run useless: you'd see "seed 742 lost an acknowledged write", rerun seed 742 with logging, and get a clean run. Other common leaks of nondeterminism to watch for: iterating a `HashMap` keyed by objects without a stable `hashCode`, `System.nanoTime()` or `Instant.now()` in node code, and real threads.
