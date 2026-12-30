importance: 3

---

# A performance CI plan

Your team owns an orders service with three hot paths: `GET /orders` (list, uses the database), `POST /orders/export` (CSV export, CPU-heavy), and an in-process price cache. CI runs on shared cloud runners.

Write the plan: which checks run on every pull request, which on some, which nightly, and one explicit budget number for each layer. Say what blocks a merge.
