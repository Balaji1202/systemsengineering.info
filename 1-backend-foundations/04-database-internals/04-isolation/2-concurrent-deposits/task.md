importance: 4

---

# Twenty deposits at once

Write a program that sets account 2's balance to 10000, then runs 20 deposits of 100 concurrently on virtual threads, and prints the final balance (it should be 12000). Implement the deposit two ways:

1. **Read-modify-write**: in a transaction at the default level, `SELECT balance`, add 100 in Java, `UPDATE ... SET balance = ?`.
2. **Atomic**: a single `UPDATE accounts SET balance = balance + ? WHERE id = 2`.

Run each version a few times. How many deposits does each lose? Explain why the atomic version is safe at Read Committed although it doesn't change the isolation level.
