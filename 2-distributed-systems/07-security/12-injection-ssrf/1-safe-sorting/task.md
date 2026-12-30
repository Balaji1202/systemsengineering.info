importance: 5

---

# Safe sorting

`GET /orders?sort=total&dir=desc` lists the current user's orders in the order the client asks for. Column names and `ASC`/`DESC` can't be bind parameters. Write `list(Connection db, String owner, String sort, String dir)` so that `sort` may be `created` or `total`, `dir` may be `asc` or `desc`, and anything else is rejected before any SQL is built. Show that `total; DROP TABLE orders` and `asc, (SELECT 1)` are refused.
