importance: 5

---

# ETag and gzip on a real server

Write a server (`com.sun.net.httpserver`) that serves the 3,000-product list from the article at `/products`, with:

- gzip level 1 when the request says `Accept-Encoding: gzip`,
- an `ETag` computed from the content, and `304 Not Modified` with no body when the request's `If-None-Match` matches.

Check all three cases with `curl` (`-w "%{http_code} %{size_download}"` prints the status and the body size).
