importance: 4

---

# Cool down the hot pod

The orders service calls the payments service through a Kubernetes Service, with one shared `HttpClient`. The payments team reports that one of their six pods runs at 90 percent CPU while the others idle, and that scaling payments to 12 pods didn't help at all.

1. Explain both observations.
2. Change the article's `ConnectionBalancing` program so that a single long-lived caller still spreads its requests across all three pods, without giving up connection reuse entirely. Show the distribution for 300 requests.
3. Name one fix that needs no change to the calling code.
