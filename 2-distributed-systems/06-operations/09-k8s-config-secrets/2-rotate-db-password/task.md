importance: 5

---

# Rotate without downtime

The orders service connects to PostgreSQL as user `orders_app`. It has 6 pods, each with a HikariCP pool of 10 connections, and reads the password from the environment variable `DB_PASSWORD`, set from the Secret `orders-db`. The password leaked into a CI log and must be rotated today, without downtime.

Write the step-by-step procedure, with the SQL and `kubectl` commands, and say how you verify each step. Then say what you'd change so the next rotation is easier.
