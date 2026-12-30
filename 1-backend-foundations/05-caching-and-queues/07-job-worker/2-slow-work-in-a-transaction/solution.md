The design is correct, and for short jobs it's a fine choice. With long jobs it has real costs:

- **A connection per job in progress.** Each worker holds a database connection, inside a transaction, for the full 30 seconds. Fifty workers pin fifty connections doing nothing, and connections are a scarce resource: PostgreSQL's default `max_connections` is 100, and every connection is a server process.
- **Long transactions hold back cleanup.** While a transaction is open, PostgreSQL can't remove row versions that it might still need to see. With a steady stream of 30-second transactions, dead rows accumulate in busy tables, including `jobs` itself, and queries slow down. [How PostgreSQL stores data](info:postgres-storage) explains why.
- **No progress is visible.** The job's row says `ready` until the commit, so you can't see what's running, for how long, or by whom.
- **Network trouble is ambiguous.** If the worker's connection drops after the work's external effect (an email, a payment) but before the commit, the job rolls back and runs again. That's the same "crash after the effect" case as before, so the effect still needs to be idempotent.

The lease design keeps transactions to milliseconds: one to claim, one to finish. The lease column costs a little complexity, and buys short transactions, visible state, and a database that stays healthy under long jobs.
