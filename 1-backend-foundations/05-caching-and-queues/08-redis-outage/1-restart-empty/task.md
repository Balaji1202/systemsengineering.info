importance: 4

---

# Restart Redis empty

The drill's `cold` scenario starts with Redis up but empty, as after a restart without persistence. Before running it, predict what the database will see. Then run it three ways: `cold`, `cold coalesce`, and `cold local coalesce`.

Was it as bad as `down`? Why or why not? Describe a system where restarting the cache empty *would* be as bad, and what you'd do about it.
