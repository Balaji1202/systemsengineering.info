importance: 5

---

# A retry loop for Serializable

Write a helper that runs a piece of database work in a `SERIALIZABLE` transaction and retries it when it fails with a serialization failure (`40001`) or a deadlock (`40P01`):

```java
interface Work<T> {
    T run(Connection c) throws SQLException;
}

static <T> T serializable(Work<T> work) throws SQLException, InterruptedException { ... }
```

Give up after five attempts, and wait a short random time between attempts.

Use it to implement the on-call rule from the article as `goOffCall(String engineer)`: count the engineers on call, and go off call only if there are at least two. Run `goOffCall("asha")` and `goOffCall("ravi")` concurrently on two virtual threads, starting with both on call. Exactly one should go off call, whatever the timing.
