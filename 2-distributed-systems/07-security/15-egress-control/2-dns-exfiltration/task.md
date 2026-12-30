importance: 3

---

# DNS as a way out

A sandbox has no HTTP access, but it can resolve host names through the cluster's DNS server, because "everything needs DNS".

1. Explain how a program in it could send a 2 KB file to an attacker.
2. How does the `CONNECT` proxy design make DNS unnecessary for the sandbox?
3. If some tool really needed name resolution inside the sandbox, what would you do instead of opening port 53?
