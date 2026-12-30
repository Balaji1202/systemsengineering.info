importance: 5

---

# Put comments under RLS

Customers can comment on tickets. Add a `ticket_comments` table to the database from the article, with `id`, `tenant_id`, `ticket_id` and `body`, and protect it with row-level security the same way as `tickets`.

Then, connected as `tenant_app`, check three things:

1. As Acme, you can add a comment to Acme's ticket 1 and read it back.
2. As Acme, you **can't** attach a comment to ticket 3, which belongs to Globex, even if you put Acme's `tenant_id` on the comment row.
3. As Globex, you see no comments.

Point 2 is the interesting one. A plain `ticket_id bigint REFERENCES tickets` isn't enough. Why not? (Hint: the article says something about constraint checks and RLS.)
