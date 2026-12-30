importance: 4

---

# Compare version vectors

Write `compare(Map<String, Integer> a, Map<String, Integer> b)` that returns `EQUAL`, `BEFORE` (b descends from a), `AFTER` (a descends from b) or `CONCURRENT`. A replica missing from a map counts as 0.

Test it with these five cases:

```java
compare(Map.of("r1", 2, "r2", 1), Map.of("r1", 2, "r2", 1));   // EQUAL
compare(Map.of("r1", 1), Map.of("r1", 2, "r2", 1));            // BEFORE
compare(Map.of("r1", 3, "r2", 1), Map.of("r1", 2, "r2", 1));   // AFTER
compare(Map.of("r1", 2, "r2", 0), Map.of("r1", 1, "r2", 1));   // CONCURRENT
compare(Map.of("r3", 1), Map.of("r1", 1));                     // CONCURRENT
```

Then explain what a store should do with two `CONCURRENT` versions of a shopping cart.
