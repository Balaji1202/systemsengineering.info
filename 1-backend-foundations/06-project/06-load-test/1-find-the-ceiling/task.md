importance: 5

---

# Predict, then find the ceiling

On your machine:

1. Start the API with `POOL_SIZE=1`, warm it up, and measure the median latency at a low rate (say 200 requests per second). Use it to predict the throughput ceiling with Little's law.
2. Find the real ceiling with `LoadGen`, raising the rate until achieved throughput stops following the offered rate.
3. Repeat with `POOL_SIZE=4`. Does the ceiling grow four times? If not, what else became the limit?

Run each measurement at least twice.
