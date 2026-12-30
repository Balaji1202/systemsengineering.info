importance: 3

---

# Handle a broken connection

Your product syncs CRM deals into a tenant's workspace every 10 minutes, and an assistant can create CRM tasks on the user's behalf. Decide what the system does in each case below: retry, mark the connection, notify someone (who?), and what the user or agent sees.

1. The token endpoint times out twice in a row.
2. A refresh returns `invalid_grant`.
3. An API call returns 401 one minute after a successful refresh.
4. An API call returns 403 with an "insufficient scope" error when the assistant tries to create a task.
5. An admin reconnects, but approves a different CRM org than the one previously connected.
