importance: 4

---

# Store the offset with the result

Write a consumer that needs no dedup table. Processing a record inserts its number into `credits (payment_id int NOT NULL)`, a table with **no** unique key. In the same transaction, it saves the next offset to read in `consumer_position (topic text PRIMARY KEY, next_offset bigint NOT NULL)`.

On startup, the consumer reads `consumer_position` and seeks there, ignoring Kafka's committed offsets. Crash after 450 records, restart, and show that `credits` ends with exactly 1,000 rows and 1,000 distinct values.

Hint: with `assign` instead of `subscribe`, you choose the partition yourself and can `seek` right away.
