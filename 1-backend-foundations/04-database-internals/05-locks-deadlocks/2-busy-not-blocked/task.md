importance: 3

---

# Busy, not blocked

An admin screen lets support staff edit an account. Two people opening the same account at once should not both edit it, but the second one shouldn't sit waiting either: they should see "someone else is editing this account".

Write `startEdit(Connection c, int id)` that locks the account row for the edit, or returns a "busy" message immediately if another transaction already holds it. Demonstrate it with two connections: the first starts editing account 3, the second tries and is told it's busy, then the first commits and the second tries again successfully.

(Holding a lock while a person edits is fine for a short-lived admin action on one row; for longer edits, prefer the optimistic version check.)
