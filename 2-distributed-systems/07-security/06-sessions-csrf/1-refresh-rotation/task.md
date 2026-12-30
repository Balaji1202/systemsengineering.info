importance: 5

---

# Refresh token rotation with reuse detection

Write a refresh token store with two operations: `login(user)` returns a first refresh token, and `refresh(token)` returns a new token and retires the presented one. If a retired token is ever presented again, revoke every token from the same login (the "family") and return nothing.

Then test the theft scenario: the app holds `r1`; an attacker copies it; the app refreshes with `r1` and gets `r2`; the attacker replays `r1`. What happens to the attacker, and what happens to the app's next refresh with `r2`? Why is the second outcome the right one?
