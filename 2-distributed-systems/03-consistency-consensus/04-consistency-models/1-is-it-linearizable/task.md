importance: 5

---

# Is it linearizable?

A register starts at 0. Times are in milliseconds; each operation runs from its start to its end time. For each history, say whether it's linearizable. If it is, give an order of the operations that explains it; if not, say which read is impossible.

1. A: `write(1)` from 0 to 10. B: `read → 1` from 5 to 6. C: `read → 0` from 7 to 8.
2. A: `write(1)` from 0 to 10. B: `read → 1` from 12 to 13. C: `read → 0` from 11 to 14.
3. A: `write(1)` from 0 to 10. B: `write(2)` from 2 to 4. C: `read → 1` from 12 to 13.
