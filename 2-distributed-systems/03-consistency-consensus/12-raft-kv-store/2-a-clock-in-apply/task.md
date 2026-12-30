importance: 4

---

# A clock in apply

Write a state machine whose `apply` for `stamp <key>` stores `System.nanoTime()` under the key. Run one `stamp order:7` on a three-node cluster, let it settle, and print each node's state and the observer's violation count.

What happened, why didn't the observer notice, and how should a "stamp with the current time" command really work?
