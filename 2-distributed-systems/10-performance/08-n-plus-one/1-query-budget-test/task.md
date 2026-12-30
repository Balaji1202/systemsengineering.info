importance: 5

---

# A query budget that fails on N+1

Write a wrapper around `java.sql.Connection` that counts every statement execution. Use it to check the three methods from the article (`nPlusOne`, `join`, `batched`) against a budget of at most 3 queries for the order list, and print `OK` or `FAIL` for each.

Hint: `java.lang.reflect.Proxy` can implement the `Connection` and `PreparedStatement` interfaces for you, forwarding every call to the real object.
