importance: 5

---

# Make the duplicates harmless

Change the "commit after processing" consumer from the article so that processing a record means inserting its number into a Postgres table `credited (payment_id int PRIMARY KEY)` with `ON CONFLICT DO NOTHING`. Keep the crash after 450 records.

Count how many records the consumer handled in total and how many rows the table has at the end. Read the database password from the `PGPASSWORD` environment variable.
