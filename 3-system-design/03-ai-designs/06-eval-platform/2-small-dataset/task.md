importance: 3

---

# A gate on 60 cases

A team's gate uses a test set of 60 cases with one run each. Their pass rate is around 70%. They want the gate to catch regressions of 3 points. A PR shows a 5-point drop and the gate passes it, because "the interval includes zero".

1. Roughly how wide is the 95% interval on a single run's pass rate with 60 cases?
2. Is the gate broken?
3. What would you change, in what order, to let it detect smaller regressions?
