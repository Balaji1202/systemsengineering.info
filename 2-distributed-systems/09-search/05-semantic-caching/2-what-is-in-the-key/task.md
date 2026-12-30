importance: 5

---

# What is in the key

A teammate proposes a simpler cache table for the support assistant: `(question_hash, embedding, answer, expires_at)`, shared by all tenants "because the help center is mostly the same for everyone". The assistant searches each tenant's own knowledge base, filtered by the user's groups, and the team changes its system prompt about once a week.

Describe three concrete incidents this design would cause, and the column that would have prevented each.
