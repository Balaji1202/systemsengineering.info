```bash
docker exec pg-primary psql -U postgres -c "CREATE TABLE invoices AS SELECT g AS id FROM generate_series(1, 5) g"
docker exec pg-replica psql -U postgres -c "SELECT count(*) FROM invoices"     # 5
docker exec pg-primary psql -U postgres -c "DROP TABLE invoices"
docker exec pg-replica psql -U postgres -c "SELECT count(*) FROM invoices"
```

```
ERROR:  relation "invoices" does not exist
LINE 1: SELECT count(*) FROM invoices
                             ^
```

The replica dropped the table as soon as it replayed the change, which on a healthy replica is a few milliseconds later, before you could even type the next command.

To recover it you need **history**: a base backup plus the archived WAL from before the drop, so you can restore to a point in time just before the mistake (point-in-time recovery, which tools like pgBackRest or a managed database's backup feature provide). Replication is designed to keep a copy of the *present*, as fast as possible; that's exactly what makes it copy mistakes. Some teams also run a **delayed replica** (`recovery_min_apply_delay = '1h'`), which gives an hour to notice a mistake, but that's a complement to backups, not a replacement.
