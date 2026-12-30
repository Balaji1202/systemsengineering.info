importance: 4

---

# The redirect bypass

An avatar import feature only fetches from one partner host, checked with an allow-list on the URL. The fetcher uses `HttpClient.Redirect.NORMAL`. Simulate it locally: an "internal" server on `127.0.0.1:8977` that returns a fake secret, and the "partner" on `localhost:8978` that answers every request with a `302` to the internal server. Allow only `localhost:8978`.

1. Show that the allow-listed fetcher returns the internal secret.
2. Fix it so every hop is checked, and show the fix working.
