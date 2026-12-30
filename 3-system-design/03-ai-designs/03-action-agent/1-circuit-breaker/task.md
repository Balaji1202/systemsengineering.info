importance: 4

---

# A circuit breaker on refunds

Create the `actions` table and its partial unique index from the article in your own database.

1. Insert a pending refund for order `A-10456`, then try to insert a second one for the same order. What happens? Then reject the first and insert the second again. What happens now, and why is that the right behavior?
2. Normally the agent auto-approves about $500 of refunds an hour. Write the query the action service runs before auto-approving a refund: if auto-approved refunds in the last hour already exceed $1,000, the new refund must go to a human instead.
3. Insert 40 auto-approved $40 refunds (`decided_by = 'policy'`, status `succeeded`) with `generate_series` and run your query.
