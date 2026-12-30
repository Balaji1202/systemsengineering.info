```bash
docker exec -it se-postgres psql -U postgres -d shop \
  -c "CREATE TABLE notes (body text)" \
  -c "INSERT INTO notes VALUES ('still here')"

docker rm -f se-postgres

docker run -d --name se-postgres \
  -e POSTGRES_PASSWORD="$PGPASSWORD" \
  -p 127.0.0.1:5432:5432 \
  -v se-pgdata:/var/lib/postgresql \
  postgres:18

docker exec -it se-postgres psql -U postgres -d shop -c "SELECT * FROM notes"
```

```
    body
------------
 still here
(1 row)
```

If the last command says the server is starting up, wait a second and run it again.

The new container mounted the same volume, found an existing database cluster in it, and started that cluster instead of creating a new one. That's also why it ignored `POSTGRES_PASSWORD` this time.

Without `-v`, the image still declares `/var/lib/postgresql` as a volume, so Docker would have created an **anonymous** volume with a random name. `docker rm -f` leaves that volume behind, but the new container gets a fresh anonymous volume, so it would start with an empty cluster: no `shop` database and no `notes` table. The old data would sit unused in a volume you'd have to find with `docker volume ls`. Naming the volume is what lets you reattach it.

Clean up with `DROP TABLE notes;` if you like.
