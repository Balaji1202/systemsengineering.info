importance: 3

---

# Write down an old decision

In [the capstone RFC](info:capstone-rfc) the service used Postgres as its job queue (with `FOR UPDATE SKIP LOCKED`) instead of a dedicated message broker.

Write ADR-001 for that decision, as if you were documenting it six months later. Include at least one number in the context, at least two alternatives, and a concrete "revisit when" condition.
