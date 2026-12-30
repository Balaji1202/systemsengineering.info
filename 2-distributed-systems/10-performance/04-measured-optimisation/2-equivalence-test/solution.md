```java
import java.util.*;

// The optimized handler must return exactly what the original returns, for many queries.
public class Equivalence {
    public static void main(String[] args) {
        var slow = Search.Fixes.parse("");
        var fast = Search.Fixes.parse("compile,match,sortkey,builder");
        var queries = new ArrayList<>(List.of("special", "deluxe", "basic", "", "lamp", "model 1",
                                              "no such product", "SPECIAL", "é"));
        for (int i = 0; i < 100; i++) queries.add("model " + i);   // numbers that match some names
        int failures = 0;
        for (String q : queries) {
            String expected = Search.handle(q, slow), actual = Search.handle(q, fast);
            if (!expected.equals(actual)) {
                failures++;
                System.out.printf("DIFFERENT for q=\"%s\": %d vs %d bytes%n", q, expected.length(), actual.length());
            }
        }
        System.out.printf("%d queries, %d differences%n", queries.size(), failures);
    }
}
```

With the article's fixes:

```
109 queries, 0 differences
```

With the broken sort key, the last lines of the output are:

```
DIFFERENT for q="model 93": 508 vs 508 bytes
DIFFERENT for q="model 95": 449 vs 449 bytes
DIFFERENT for q="model 99": 449 vs 449 bytes
109 queries, 56 differences
```

The responses have the same length, so a test that only checked sizes or counts would pass. The original key pads the price with zeros, so it sorts numerically as a string; the "faster" key doesn't, so `"12500-7"` sorts before `"9900-3"`. Same items, wrong order.

Two lessons. Compare the whole output, not a summary of it. And keep this program as a test next to the benchmark: every future optimization should run it, because "faster and slightly wrong" is the most common way an optimization goes bad.
