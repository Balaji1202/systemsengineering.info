For the URL shortener:

| Imagined failure | Mitigation to add now |
|---|---|
| A phishing campaign used our links; browsers flagged our whole domain as unsafe, breaking every link. | Scan destinations at creation and periodically against blocklists; fast disable path with CDN purge; rate limit creation per client; a separate domain for untrusted users' links. |
| The Redis cluster failed during a viral spike; all reads hit the database and it fell over. | In-process caches for hot codes, request coalescing on misses, load shedding at the redirect service, and a drill that kills Redis under load ([Surviving a Redis outage](info:redis-outage)). |
| The code secret leaked in a log, and someone enumerated all links. | Keep the secret in a secret manager, never in logs or config files ([Secrets management](info:secrets-management)); for sensitive links, use long random codes instead. |
| Storage grew to 40 TB because a bulk customer created billions of single-use links. | Per-customer quotas, default expiry for API-created links, and a storage-growth alert. |
| A migration added a column with a default and locked the table for an hour. | Review migrations for locking behavior; use expand-and-contract changes and test them against a production-sized copy. |

The value isn't the exact list: it's that each imagined failure points at a concrete mitigation you can add today, cheaply.
