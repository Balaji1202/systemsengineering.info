importance: 2

---

# Fit the Universal Scalability Law

The pool sweep in [Connection pooling](info:connection-pooling) measured these throughputs on a 2-CPU database:

```
pool size    2      4      8      16     32     64
queries/s  7195  11425  10387   6526   5376   5388
```

Write a program that fits `λ`, `α`, and `β` of the USL to these points (a brute-force grid search minimizing relative squared error is enough), prints the predicted peak `N = √((1 − α) / β)`, and compares the model with the measurements. How good is the fit?
