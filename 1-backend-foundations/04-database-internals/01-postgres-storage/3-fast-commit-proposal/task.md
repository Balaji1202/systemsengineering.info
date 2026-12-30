importance: 4

---

# The quick performance fix

Your order service is slow under load, and a teammate's pull request changes two Postgres settings "to make commits faster":

```
fsync = off
synchronous_commit = off
```

For each setting, explain what can go wrong after a crash, and whether you'd accept it for (a) the `orders` and `payments` tables, and (b) a separate database that stores page-view analytics events.
