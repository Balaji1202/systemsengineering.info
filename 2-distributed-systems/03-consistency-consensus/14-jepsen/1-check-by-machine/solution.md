```java
import java.util.List;

/** The three histories from the consistency-models task, checked by machine. */
public class CheckHistories {
    static Linearizability.Op w(int client, String v, long from, long to) {
        return new Linearizability.Op(client, Linearizability.Kind.WRITE, v, from, to);
    }

    static Linearizability.Op r(int client, String v, long from, long to) {
        return new Linearizability.Op(client, Linearizability.Kind.READ, v, from, to);
    }

    public static void main(String[] args) {
        // Times in ms; all invoke and complete times are distinct, as the checker requires.
        System.out.println("1: " + Linearizability.check(List.of(w(1, "1", 0, 10), r(2, "1", 5, 6), r(3, "0", 7, 8)), "0"));
        System.out.println("2: " + Linearizability.check(List.of(w(1, "1", 0, 10), r(2, "1", 12, 13), r(3, "0", 11, 14)), "0"));
        System.out.println("3: " + Linearizability.check(List.of(w(1, "1", 0, 10), w(2, "2", 2, 4), r(3, "1", 12, 13)), "0"));
        // An unknown write: it may or may not have happened, so both reads are fine.
        System.out.println("4: " + Linearizability.check(List.of(w(1, "1", 0, Linearizability.UNKNOWN),
                r(2, "0", 5, 6), r(3, "1", 7, 8)), "0"));
    }
}
```

```
1: false
2: false
3: true
4: true
```

The machine agrees with the hand analysis: 1 and 2 aren't linearizable, 3 is (order: `write(2)`, `write(1)`, `read → 1`).

History 4 is linearizable because an unknown write may take effect at any moment after its invocation. The checker places it between the two reads: `read → 0`, `write(1)`, `read → 1`. Had the reads been the other way round (`read → 1` then `read → 0`), no placement would work. And if no read had ever returned 1, the checker could simply leave the write out: it may never have happened. This is why a test harness must record timeouts as unknown rather than as failures: a "failed" write that a later read observes would look like a phantom value.
