importance: 5

---

# Let Server-Timing guide the fix

Run `TimedServer` from the article and look at its `Server-Timing` header, with `curl` and in your browser's DevTools (open `http://localhost:8086/orders`, then the Network panel, the request, and its Timing tab).

The header says connection setup costs more than the query. Change the server to borrow connections from a HikariCP pool of 4 instead of opening one per request, keep the same `Server-Timing` entries, and compare the numbers.
