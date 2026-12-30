```java
/** Does every write quorum of size w overlap every read quorum of size r, among n nodes? */
public class Quorums {
    static boolean alwaysOverlap(int n, int w, int r) {
        for (int write = 0; write < 1 << n; write++) {
            if (Integer.bitCount(write) != w) continue;
            for (int read = 0; read < 1 << n; read++) {
                if (Integer.bitCount(read) == r && (write & read) == 0) return false;   // found disjoint sets
            }
        }
        return true;
    }

    public static void main(String[] args) {
        int n = 5;
        for (int w = 1; w <= n; w++) {
            StringBuilder row = new StringBuilder("w=" + w + ":");
            for (int r = 1; r <= n; r++) row.append(alwaysOverlap(n, w, r) ? "  r=" + r + " yes" : "  r=" + r + " no ");
            System.out.println(row);
        }
    }
}
```

```
w=1:  r=1 no   r=2 no   r=3 no   r=4 no   r=5 yes
w=2:  r=1 no   r=2 no   r=3 no   r=4 yes  r=5 yes
w=3:  r=1 no   r=2 no   r=3 yes  r=4 yes  r=5 yes
w=4:  r=1 no   r=2 yes  r=3 yes  r=4 yes  r=5 yes
w=5:  r=1 yes  r=2 yes  r=3 yes  r=4 yes  r=5 yes
```

The rule: they always overlap exactly when **`w + r > n`**. (Two sets whose sizes add up to more than `n` can't both fit in `n` nodes without sharing one.)

For a read-heavy workload, `w = 5, r = 1` makes reads as cheap as possible, but a single unreachable replica blocks every write. `w = 4, r = 2` is a common compromise: reads ask two replicas, and writes survive one replica being down.

Overlap alone isn't linearizability, though. A read that overlaps an in-progress write can see the new value on one replica and the old one on the next read, and sloppy quorums (writing to substitute nodes during failures) break the overlap. Dynamo-style quorums give you "usually up to date", not the guarantees of a consensus protocol.
