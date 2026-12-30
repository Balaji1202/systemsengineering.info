importance: 3

---

# Choose a model

For each workload, choose how you'd run it (event loop, virtual threads, a bounded pool of platform threads, or separate processes) and name the failure your choice avoids:

1. A gateway holding 50,000 WebSocket connections that relay chat messages.
2. An endpoint that resizes uploaded images.
3. A service that runs SQL snippets typed by customers in a "playground".
4. An API whose handlers each make three JDBC queries and one HTTP call.
