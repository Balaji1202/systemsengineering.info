`set = (set - 1) & members` walks through every subset of a bitmask, which is all we need for five nodes:

```java
import java.util.ArrayList;
import java.util.List;

/** During a membership change, can a majority of the old configuration and a majority of the new one be disjoint? */
public class Reconfigure {
    /** All majorities of the given members, as bitmasks over node ids. */
    static List<Integer> majorities(int members) {
        List<Integer> result = new ArrayList<>();
        int size = Integer.bitCount(members);
        for (int set = members; set > 0; set = (set - 1) & members) {   // every subset of members
            if (Integer.bitCount(set) > size / 2) result.add(set);
        }
        return result;
    }

    static String names(int set) {
        StringBuilder sb = new StringBuilder("{");
        for (int i = 0; i < 5; i++) if ((set & 1 << i) != 0) sb.append(sb.length() > 1 ? "," : "").append("ABCDE".charAt(i));
        return sb.append("}").toString();
    }

    static void check(String label, int oldConfig, int newConfig) {
        for (int a : majorities(oldConfig)) {
            for (int b : majorities(newConfig)) {
                if ((a & b) == 0) {
                    System.out.println(label + ": DISJOINT, e.g. old " + names(a) + " and new " + names(b));
                    return;
                }
            }
        }
        System.out.println(label + ": every old majority overlaps every new majority");
    }

    public static void main(String[] args) {
        int abc = 0b00111, abcd = 0b01111, abcde = 0b11111;
        check("3 -> 5 (A,B,C -> A,B,C,D,E)", abc, abcde);
        check("3 -> 4 (A,B,C -> A,B,C,D)", abc, abcd);
        check("4 -> 5 (A,B,C,D -> A,B,C,D,E)", abcd, abcde);
    }
}
```

```
3 -> 5 (A,B,C -> A,B,C,D,E): DISJOINT, e.g. old {B,C} and new {A,D,E}
3 -> 4 (A,B,C -> A,B,C,D): every old majority overlaps every new majority
4 -> 5 (A,B,C,D -> A,B,C,D,E): every old majority overlaps every new majority
```

Growing from three to five in one step is unsafe: {B, C} is a majority of the old configuration and {A, D, E} a majority of the new one, with no node in common. Each single-server step is safe.

The reason: with old size `n`, a majority of the old configuration has more than `n/2` nodes, and a majority of the new one (size `n+1`) has more than `(n+1)/2`. Together that's more than `n + 1/2` nodes, so at least `n + 1` nodes, but there are only `n + 1` nodes in total counting the newcomer, and the newcomer can't be in the old majority. Two sets that large drawn from the same `n + 1` nodes must share one. The same counting works for removing a node. With two nodes added at once, the total grows to `n + 2`, and the sizes no longer force an overlap.
