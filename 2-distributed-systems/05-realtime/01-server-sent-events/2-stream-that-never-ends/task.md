importance: 4

---

# The stream that never ends

A teammate removes the `done` event: "the client can tell the run is over because the server closes the connection". In the browser's Network tab, you now see the events request repeat every few seconds, forever, long after the run finished. Each repeat gets a `200` and an empty body.

Explain what's happening. Then explain why the opposite mistake, a client that closes its `EventSource` whenever the connection drops, is also wrong.
