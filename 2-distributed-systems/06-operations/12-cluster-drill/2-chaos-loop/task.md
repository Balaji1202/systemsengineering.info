importance: 3

---

# Graceful or forced?

Run the article's random pod deletion loop twice against the orders Deployment, with a request loop running inside the cluster: once with normal deletions, once with `--grace-period=0 --force` added. Before running, predict the failure counts for each. Afterwards, explain the difference, and say which real-world event each run simulates.
