importance: 3

---

# Rename a column during a rolling deploy

The `customers` table has a column `phone` that should become `phone_e164`. The service runs as four instances, deployed one at a time.

Why does a single migration `ALTER TABLE customers RENAME COLUMN phone TO phone_e164` together with the new code fail during the deploy? Describe a sequence of migrations and deploys that works.
