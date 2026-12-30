importance: 3

---

# Refuse ambiguous bodies

Our parser only understands `Content-Length`. What does it do today with these two requests?

```
POST / HTTP/1.1
Content-Length: 3
Content-Length: 30

abc
```

```
POST / HTTP/1.1
Transfer-Encoding: chunked
Content-Length: 3

abc
```

Why is that dangerous when your server sits behind a proxy that parses HTTP too? Change the parser to answer `400` for repeated `Content-Length` headers and `501 Not Implemented` for any `Transfer-Encoding`.
