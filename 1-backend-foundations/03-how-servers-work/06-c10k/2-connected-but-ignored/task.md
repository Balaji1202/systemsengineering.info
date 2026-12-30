importance: 4

---

# Connected, but ignored

A client opens 3,000 connections to a Java server whose file descriptor limit is 1,024. Every `connect` succeeds.

1. Why did they succeed?
2. What happens to the client's requests on connections the server never accepted?
3. Where on the server can you see those connections, and what would you alert on?
