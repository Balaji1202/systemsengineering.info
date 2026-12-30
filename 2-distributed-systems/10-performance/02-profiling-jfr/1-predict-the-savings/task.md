importance: 5

---

# Predict the saving before you fix

The `ProfileByLine` output in the article attributes 83.6% of CPU samples to `Search.sortKey:46`, the `String.format` call.

Suppose you fix only that line (precompute each product's sort key once, `-Dfixes=sortkey`) and the fix makes the line cost nothing. The service was CPU-bound at about 2,200–3,000 requests per second.

1. What is the most throughput can improve? Use the share from the profile.
2. Why is that an upper bound and not an estimate?
3. Run the service with no fixes and with `-Dfixes=sortkey`, three times each, interleaved, and compare with your prediction.
