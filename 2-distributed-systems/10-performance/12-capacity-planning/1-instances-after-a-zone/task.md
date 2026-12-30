importance: 5

---

# How many instances?

A checkout service's forecast peak is 6,000 requests per second. A load test showed one instance meets the SLO (p99 under 200 ms) up to 450 requests per second; the knee is around 500. You run in three zones and must survive losing one zone at peak, plus one more instance being down for a deploy.

How many instances do you run, and how many per zone? Show the steps.
