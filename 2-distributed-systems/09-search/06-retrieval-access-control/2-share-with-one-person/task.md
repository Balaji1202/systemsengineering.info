importance: 4

---

# Share with one person

Larkspur wants to share single documents with single people, such as an offer letter visible only to user `u-42`.

Add an `allowed_users text[]` column to `kb_chunks` (default empty), insert an offer letter for `u-42` in tenant 1 with no groups, and replace the policy so a row is visible if the tenant matches and either a group overlaps or the user is listed. Keep deny-by-default: if `app.user_id` isn't set, user shares must not match.

Check it as `u-42`, as `u-7`, and with no user set.
