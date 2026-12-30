importance: 4

---

# Remove a node

Using the `ConsistentHashing` class, write `RemoveNode.java` that starts with five nodes (200 virtual nodes each) and removes `cache-2`. Measure:

1. What percentage of keys move, compared with `hash % N` going from 5 to 4?
2. Do any keys move that weren't on `cache-2`?
3. Where do `cache-2`'s keys go?
