importance: 5

---

# A transfer endpoint

Put the ledger behind HTTP with the JDK's `com.sun.net.httpserver.HttpServer`, in a new file `TransferServer.java` next to `Ledger.java` (Java compiles the other file in the same folder on demand, so you can call `Ledger.transfer` directly).

`POST /transfers` takes an `Idempotency-Key` header and a form body `from=1&to=2&amount=2500`, and answers with JSON:

- `200` and the transfer id on success, and **the same answer** when the same request is repeated with the same key;
- `409` for insufficient funds;
- `422` when a key is reused for a *different* transfer (another amount or other accounts);
- `400` for a missing key or a malformed body.

Test it with `curl`, sending the same request twice.
