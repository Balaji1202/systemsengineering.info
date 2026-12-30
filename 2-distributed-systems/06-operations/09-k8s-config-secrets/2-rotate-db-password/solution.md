PostgreSQL allows one password per role, so the overlap comes from a second role.

**1. Create the new credential alongside the old one.**

```sql
CREATE ROLE orders_app_v2 LOGIN PASSWORD '<new password from the secrets manager>';
GRANT orders_app TO orders_app_v2;            -- inherits every privilege of the old role
```

Objects created by the old role stay owned by it; granting membership gives the new role the same access. Verify by connecting as `orders_app_v2` and running a typical query.

**2. Update the Secret** with the new user and password, without writing them into a file in the repository:

```bash
kubectl -n orders create secret generic orders-db \
  --from-literal=username=orders_app_v2 \
  --from-literal=password="$NEW_PASSWORD" \
  --dry-run=client -o yaml | kubectl apply -f -
```

**3. Roll the pods**, because environment variables are read only at startup:

```bash
kubectl -n orders rollout restart deployment/orders
kubectl -n orders rollout status deployment/orders
```

The rolling update replaces pods one at a time; old pods keep working with the old password, new pods use the new one. Both roles work during the overlap, so nothing fails.

**4. Verify nothing uses the old role:**

```sql
SELECT usename, count(*) FROM pg_stat_activity WHERE datname = 'orders' GROUP BY usename;
```

Expect only `orders_app_v2` (around 60 connections). If `orders_app` still appears, find the client (`client_addr`, `application_name`): perhaps a cron job or a reporting tool nobody remembered.

**5. Revoke the old credential:**

```sql
ALTER ROLE orders_app NOLOGIN;
```

`NOLOGIN` rather than `DROP ROLE`, because the old role still owns tables and the new role inherits its privileges through membership. The leaked password is now useless.

To make the next rotation easier: read the password from a mounted file and have the pool pick up the new value for new connections (HikariCP can be given new credentials at run time through its MXBean, or the pool can be recreated); keep the secret in an external secrets manager that rotates it on a schedule and syncs it into the cluster; and alternate between two roles (`_a` and `_b`) so that every rotation follows the same script.
