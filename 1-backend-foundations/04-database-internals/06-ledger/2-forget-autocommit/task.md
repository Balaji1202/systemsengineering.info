importance: 4

---

# Forget one line

Make a copy of `Ledger.java` in another folder and delete one line from `transfer`:

```java
c.setAutoCommit(false);                      // everything below is one transaction
```

Before running it, predict what happens. Then reset the tables, run the safe test, and query the invariants yourself, including how many transfers don't have exactly two entries. Explain each symptom.
