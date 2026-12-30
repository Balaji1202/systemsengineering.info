importance: 4

---

# Measure a request waterfall

A mobile client is 80 ms (one round trip) from the API. To show the order screen it calls `/me`, then `/orders` (needs the user id), then `/order-items` (needs the first order's id). Each handler does 5 ms of work.

Simulate it: a local server whose handlers sleep 85 ms (network plus work) and a client that makes the three dependent calls, then one call to an aggregated `/order-screen` endpoint. Predict both times first, then measure.
