importance: 4

---

# How small can pids.max be for a JVM?

In the cgroup lab, the `orders` group has `pids.max` set to 20 and the shell loop could start 19 children.

1. Predict what happens if you set `pids.max` to 15 and run `run java Spin` (the program from the article).
2. Try it.
3. Measure how many threads a running JVM has, and explain the result.
