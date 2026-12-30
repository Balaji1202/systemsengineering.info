importance: 5

---

# Render a CSV without the garbage

This method renders 500 orders as CSV lines:

```java
record Order(long id, String customer, long cents) {}

static String slow(List<Order> orders) {
    String out = "";
    for (Order o : orders) {
        out += String.format("%d,%s,%d.%02d%n", o.id(), o.customer(), o.cents() / 100, o.cents() % 100);
    }
    return out;
}
```

1. Measure its bytes per call and time per call, using `ThreadMXBean.getThreadAllocatedBytes` as in the article.
2. Write a version that returns exactly the same string with far less garbage, and check that the outputs are equal before measuring.
3. There are two problems in the loop. Which one matters more? Measure a version that fixes only one of them.
