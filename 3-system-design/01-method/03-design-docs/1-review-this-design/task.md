importance: 5

---

# Review this design

Review this excerpt from a design doc. Write five comments, each labeled *blocking*, *important* or *suggestion*, each naming a scenario and its consequence.

> **Proposal: account balance service.** Users top up a wallet and spend from it. We store one row per user, `wallets(user_id, balance numeric)`. A top-up reads the balance, adds the amount in Java, and writes it back. Spending does the same with subtraction, after checking the balance is enough. The payment provider calls our webhook when a top-up succeeds, and we apply it. We use Redis as a cache for balances so the app loads fast; the cache is updated after each write. We expect 200 operations per second. We considered no alternatives because this is the simplest design.
