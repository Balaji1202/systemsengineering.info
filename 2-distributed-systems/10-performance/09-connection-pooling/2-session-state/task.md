importance: 4

---

# Watch session state leak

Configure a PgBouncer database entry in transaction mode with a pool of a single server connection:

```text
[databases]
tenantdemo = host=127.0.0.1 port=5432 dbname=postgres pool_size=1
```

Open two JDBC connections through it, "alice" and "bob". On alice, run `SET app.tenant = 'acme'`. On bob, read `current_setting('app.tenant', true)`. What does bob see? Then fix it so the setting can't leak.
