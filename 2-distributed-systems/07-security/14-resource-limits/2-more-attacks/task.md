importance: 3

---

# Five more attacks

Add these to the supervisor's attack suite. Before running, write the outcome you expect and which limit should cause it.

1. `sleep 1000`
2. Print the environment, and the environment of PID 1.
3. Unbounded shell recursion: `f() { f; }; f`
4. Write to `/tmp/../bin/evil2`, then list `/tmp/../`.
5. Start 30 background `sleep 5` processes.
