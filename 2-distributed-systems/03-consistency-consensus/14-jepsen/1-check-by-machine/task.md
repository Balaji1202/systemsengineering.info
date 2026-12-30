importance: 4

---

# Check by machine

In [consistency models](info:consistency-models) you checked three register histories by hand (the "Is it linearizable?" task). Feed them to `Linearizability.check`, with the register starting at `"0"`:

1. A: `write(1)` from 0 to 10. B: `read → 1` from 5 to 6. C: `read → 0` from 7 to 8.
2. A: `write(1)` from 0 to 10. B: `read → 1` from 12 to 13. C: `read → 0` from 11 to 14.
3. A: `write(1)` from 0 to 10. B: `write(2)` from 2 to 4. C: `read → 1` from 12 to 13.

Then add a fourth: a `write(1)` invoked at 0 whose outcome is **unknown**, a `read → 0` from 5 to 6, and a `read → 1` from 7 to 8. Predict the answer before you run it.
