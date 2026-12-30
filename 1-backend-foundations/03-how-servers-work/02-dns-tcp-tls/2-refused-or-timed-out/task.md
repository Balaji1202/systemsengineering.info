importance: 4

---

# Refused or timed out?

Write `Failures.java` that tries to open a TCP connection, with a 3-second connect timeout, to each of:

- `no-such-host.invalid`, port 443
- `localhost`, port 9
- `10.255.255.1`, port 443

For each, print the exception and how long it took. Explain each result in one sentence. Which one would hurt most if your service called it on every request without a timeout?
