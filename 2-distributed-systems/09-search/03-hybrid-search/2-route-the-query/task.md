importance: 4

---

# Route the query

The article suggests giving keyword search more weight for queries that look like identifiers and less for long natural-language questions.

Write a Java method `Weights route(String query)`, where `record Weights(double keyword, double semantic)`, that returns:

- `(1.0, 0.3)` for queries containing something identifier-like: a token with a digit (`PAY-402`, `v2.3.1`), an all-caps word of four or more letters (`ECONNRESET`), snake_case or camelCase, or a quoted phrase.
- `(0.5, 1.0)` for other queries of five words or more.
- `(1.0, 1.0)` otherwise.

Test it on: `ECONNRESET on checkout`, `error PAY-402`, `upgrade to v2.3.1`, `why does getUserById return null`, `"gift card" expired`, `how long do refunds take to reach my card`, and `refund policy`. Then say how you'd find out whether routing actually helps.
