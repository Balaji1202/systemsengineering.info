importance: 5

---

# Race twenty duplicates

Write `DuplicateTest.java`, a single-file program that sends 20 `POST /jobs` requests with the **same** `Idempotency-Key` as close to simultaneously as possible, and prints how many responses had each status code.

Run it against your API with `java DuplicateTest.java order-77`, then check how many rows have that key. What do you expect, and why?
