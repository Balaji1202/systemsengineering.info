Five comments (there are more to find):

1. **Blocking: lost updates.** Two concurrent operations on the same wallet both read balance 100, one adds 50 and the other subtracts 30, and the last write wins: the balance ends at 150 or 70 instead of 120. Use a single atomic statement (`UPDATE wallets SET balance = balance - $1 WHERE user_id = $2 AND balance >= $1`) and check the row count, or lock the row ([Locks and deadlocks](info:locks-deadlocks)).

2. **Blocking: duplicate webhooks double the top-up.** Providers deliver webhooks at least once; a retry after our slow `200` applies the top-up twice. Record the provider's event or payment id in a table with a unique constraint, in the same transaction as the balance change, and skip repeats ([Reliability patterns](info:reliability-patterns)).

3. **Blocking: no audit trail.** With only a balance column, a support question ("where did my 40 dollars go?") has no answer, and a bug that corrupts balances can't be detected or repaired. Store immutable ledger entries and derive the balance from them, as in [A double-entry ledger](info:ledger).

4. **Important: stale or wrong cached balances.** "Update the cache after each write" fails when the process crashes between the database write and the cache write, or when two updates race and write the cache in the opposite order. Users then see a wrong balance until something else overwrites it. Delete the key on write and let reads refill it, with a short TTL as a backstop, and never use the cached balance to authorize spending ([Caching patterns](info:caching-patterns)).

5. **Important: no alternatives considered.** "Simplest" is a reason, but the doc should show it was compared: at least "ledger entries plus a derived balance" and "do nothing / use the provider's stored-value feature", with why each was rejected. Reviewers will propose them otherwise.

A **suggestion** worth adding: state the numeric type and currency handling explicitly (integer minor units, one currency per wallet), since `numeric` without a scale invites rounding questions later.
