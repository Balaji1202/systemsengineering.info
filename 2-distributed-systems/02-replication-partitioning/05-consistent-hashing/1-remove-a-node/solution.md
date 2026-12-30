```java
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

public class RemoveNode {
    public static void main(String[] args) {
        List<String> keys = new ArrayList<>();
        for (int i = 0; i < 100_000; i++) keys.add("user:" + i);

        int moved = 0;
        for (String k : keys) {
            long h = ConsistentHashing.hash(k);
            if (Math.floorMod(h, 5) != Math.floorMod(h, 4)) moved++;
        }
        System.out.printf("mod N, 5 -> 4 nodes:              %4.1f%% of keys move%n", 100.0 * moved / keys.size());

        var ring = new ConsistentHashing.Ring(ConsistentHashing.nodes(5), 200);
        Map<String, String> before = new HashMap<>();
        for (String k : keys) before.put(k, ring.nodeFor(k));
        ring.remove("cache-2");
        moved = 0;
        int movedFromOthers = 0;
        Map<String, Integer> receivers = new HashMap<>();
        for (String k : keys) {
            String now = ring.nodeFor(k);
            if (!now.equals(before.get(k))) {
                moved++;
                if (!before.get(k).equals("cache-2")) movedFromOthers++;
                receivers.merge(now, 1, Integer::sum);
            }
        }
        System.out.printf("consistent hashing, 5 -> 4 nodes: %4.1f%% of keys move (%d not from the removed node)%n",
                100.0 * moved / keys.size(), movedFromOthers);
        System.out.println("the removed node's keys went to: " + receivers);
    }
}
```

Put it next to `ConsistentHashing.java` and run `java RemoveNode.java`:

```
mod N, 5 -> 4 nodes:              80.1% of keys move
consistent hashing, 5 -> 4 nodes: 19.3% of keys move (0 not from the removed node)
the removed node's keys went to: {cache-1=4399, cache-0=4969, cache-3=4207, cache-4=5697}
```

1. 19.3% of keys moved, which is exactly the share `cache-2` held. With `hash % N`, 80% moved.
2. **None.** Only the removed node's keys moved. Every other key's next point clockwise is unchanged.
3. They were **shared among all four** remaining servers, roughly evenly, because `cache-2`'s 200 points were scattered around the ring and each arc's keys went to whichever server's point came next. With a single point per server, all of them would have gone to one neighbor, doubling its load at the moment you lost capacity.
