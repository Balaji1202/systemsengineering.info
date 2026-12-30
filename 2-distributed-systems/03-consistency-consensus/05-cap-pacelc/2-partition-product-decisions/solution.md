1. **A.** Menus change rarely and a slightly stale menu harms nobody. With C, half your users would see an error page for something read-only.
2. **C** for the charge, at least. A payment taken twice, or an order accepted for a restaurant that's closed in the authoritative data, is worse than "we can't take orders right now, try again in a minute". Some businesses accept orders in A mode and reconcile, but then they need idempotency keys and a plan for conflicts, decided before the partition, not during it.
3. **A**, with a merge rule. Address edits are per user and rarely concurrent from two regions; last-write-wins per address is acceptable here *because* the conflicting writer is almost always the same person. Users keep working.
4. **A.** The courier is standing at the door and must not be blocked. "Delivered" events from the cut-off region are kept locally and synced later. Make the event idempotent (by order id and status), so a retried sync doesn't double-pay the courier.

The pattern: reads and per-user data lean to A; money and anything with a global invariant (stock, uniqueness, balances) leans to C.
