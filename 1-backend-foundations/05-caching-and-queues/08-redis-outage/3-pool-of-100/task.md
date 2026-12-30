importance: 4

---

# A bigger pool

Without the breaker, a hanging Redis pushed the p99 past 6 seconds because requests queued for the pool's 8 connections. Add a `pool100` option to the drill that sets the pool's `maxTotal` to 100, and run `hang local coalesce pool100`.

Predict the result first. Does a bigger pool make the breaker unnecessary? What does it cost?
