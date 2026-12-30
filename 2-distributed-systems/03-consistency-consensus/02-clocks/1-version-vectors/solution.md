```java
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

public class VersionVectors {
    enum Order { EQUAL, BEFORE, AFTER, CONCURRENT }

    /** Compares two version vectors: replica id -> number of writes seen from that replica. */
    static Order compare(Map<String, Integer> a, Map<String, Integer> b) {
        boolean aBigger = false, bBigger = false;
        Set<String> replicas = new HashSet<>(a.keySet());
        replicas.addAll(b.keySet());
        for (String r : replicas) {
            int x = a.getOrDefault(r, 0), y = b.getOrDefault(r, 0);
            if (x > y) aBigger = true;
            if (y > x) bBigger = true;
        }
        if (aBigger && bBigger) return Order.CONCURRENT;   // each saw something the other didn't
        if (aBigger) return Order.AFTER;                   // a descends from b
        if (bBigger) return Order.BEFORE;                  // b descends from a
        return Order.EQUAL;
    }

    public static void main(String[] args) {
        System.out.println(compare(Map.of("r1", 2, "r2", 1), Map.of("r1", 2, "r2", 1)));
        System.out.println(compare(Map.of("r1", 1), Map.of("r1", 2, "r2", 1)));
        System.out.println(compare(Map.of("r1", 3, "r2", 1), Map.of("r1", 2, "r2", 1)));
        System.out.println(compare(Map.of("r1", 2, "r2", 0), Map.of("r1", 1, "r2", 1)));
        System.out.println(compare(Map.of("r3", 1), Map.of("r1", 1)));
    }
}
```

```
EQUAL
BEFORE
AFTER
CONCURRENT
CONCURRENT
```

Two concurrent carts were each edited without seeing the other's change, for example on a phone and a laptop during a network split. Neither may simply replace the other, or an item the user added disappears. The store keeps **both** versions (Dynamo calls them siblings) and resolves them on the next read: for a cart, the union of items is a reasonable merge. Amazon's Dynamo paper describes exactly this, including its known downside: an item the user *deleted* on one side can reappear after the union.
