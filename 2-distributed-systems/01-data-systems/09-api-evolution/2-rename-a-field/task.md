importance: 4

---

# Rename a field safely

The user profile API returns `"fullName"`. The team wants it to be `"name"`. There are web clients (deployed continuously), iOS and Android apps (users update over weeks), and the profiles are also cached in Redis as JSON for an hour.

Write the expand, migrate, contract plan: what each deploy contains, and what you check before moving to the next step.
