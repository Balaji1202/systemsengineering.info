importance: 3

---

# Now a ranked feed

Product wants the feed ranked by predicted interest instead of time. A ranking model scores one candidate in about 0.2 ms on a CPU, and scores a batch of 500 in about 40 ms. The p95 budget for the whole feed request is still 300 ms.

How does the read path change? Where do candidates come from, how many do you score, and what happens to cursor pagination?
