importance: 4

---

# Paired or not

Create the eval tables from the article in your own database. Generate a dataset of 200 cases and two runs with 3 repeats each, where every case has its own difficulty and the candidate passes a little more often. (Hint: give each case a random difficulty `d` once, then make each result pass with a probability that depends on `d`, plus a small bonus for the candidate.)

1. Write the paired comparison from the article and run it.
2. Compute the half-width of the 95% interval two ways: paired (standard deviation of the per-case differences) and unpaired (as if the two runs were independent samples). Also compute the correlation between per-case baseline and candidate scores.
3. Explain the difference.
