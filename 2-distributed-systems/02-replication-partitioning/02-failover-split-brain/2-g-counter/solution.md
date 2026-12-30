Keeping the larger number loses likes: replica A goes from 10 to 12, replica B from 10 to 13. Merged, "the larger" is 13, but there were 15 likes. Adding the counts doesn't work either: merging twice would count likes twice.

A G-counter keeps **one count per replica**. Each replica only increments its own slot; merging takes the maximum of each slot; the value is the sum. Taking the maximum is safe to repeat and to apply in any order, so all replicas converge.

```java
import java.util.HashMap;
import java.util.Map;

public class GCounter {
    private final String replicaId;
    private final Map<String, Long> counts = new HashMap<>();

    GCounter(String replicaId) { this.replicaId = replicaId; }

    void increment() { counts.merge(replicaId, 1L, Long::sum); }

    long value() { return counts.values().stream().mapToLong(Long::longValue).sum(); }

    void merge(GCounter other) {
        other.counts.forEach((id, n) -> counts.merge(id, n, Math::max));
    }

    public static void main(String[] args) {
        GCounter a = new GCounter("a"), b = new GCounter("b");
        for (int i = 0; i < 10; i++) a.increment();
        b.merge(a);                                   // both at 10
        a.increment(); a.increment();                 // offline: a reaches 12
        b.increment(); b.increment(); b.increment();  // offline: b reaches 13
        a.merge(b);
        b.merge(a);
        b.merge(a);                                   // merging again changes nothing
        System.out.println(a.value() + " " + b.value());
    }
}
```

```
15 15
```

A G-counter can only grow. A counter that also decrements (unlikes) uses two G-counters, one for increments and one for decrements, and reports the difference: a PN-counter.
