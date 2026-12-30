importance: 4

---

# Update or delete?

A teammate proposes changing the write path from "update the database, then delete the cache key" to "update the database, then write the new value into the cache", so the next read is a hit.

Two requests rename product 42 at almost the same time: request A to "Lamp", request B to "Desk lamp". Describe an order of events in which the database ends up with "Desk lamp" but the cache keeps "Lamp". How long does the wrong value stay? Why can't the same thing happen with a delete?
