importance: 4

---

# Page or ticket?

For each condition below, decide whether it should page someone, open a ticket, or not alert at all, and write the PromQL expression and `for` duration for the ones that alert. The service is the orders Deployment with 6 replicas and an SLO of 99.9% of requests succeeding.

1. One pod restarted once in the last hour.
2. A pod has been OOM-killed three times in 30 minutes.
3. During a rollout, available replicas dropped to 5 for 40 seconds.
4. Available replicas have been 3 of 6 for 20 minutes; the error ratio is normal.
5. Memory working set of every pod has grown by about 2% per hour for two days and is now at 88% of the limit.
6. The error ratio has been 2% for 10 minutes.
