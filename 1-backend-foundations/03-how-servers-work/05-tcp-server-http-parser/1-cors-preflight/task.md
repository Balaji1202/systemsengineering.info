importance: 4

---

# Answer a CORS preflight

A page served from `http://localhost:8000` calls your parser server:

```js
fetch("http://localhost:9000/orders", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ sku: "A-10234", qty: 2 }),
});
```

Because of the JSON content type, the browser first sends an `OPTIONS` preflight. Extend `Http.java` so that:

- for requests whose `Origin` is exactly `http://localhost:8000`, responses carry `Access-Control-Allow-Origin` (and `Vary: Origin`),
- `OPTIONS` requests get `204 No Content` with the allowed methods and headers, and let the browser cache the answer for 10 minutes,
- other origins get no CORS headers at all.

Test with `curl -si -X OPTIONS ... -H "Origin: ..."`, and, if you like, with a real page served by `jwebserver -p 8000`.
