| Setting | Object | Delivered as | Default |
|---|---|---|---|
| `DB_HOST` | ConfigMap | environment variable | **none** |
| `DB_PASSWORD` | Secret | mounted file | none |
| `LOG_LEVEL` | ConfigMap | mounted file | `INFO` |
| `PAYMENTS_API_KEY` | Secret | mounted file (or env) | none |
| `TLS_CERT`, `TLS_KEY` | Secret (type `kubernetes.io/tls`) | mounted files | none |
| `MAX_PAGE_SIZE` | ConfigMap | environment variable | `100` |
| `FEATURE_ORDER_NOTES` | ConfigMap, or a feature-flag service | mounted file | off |

The less obvious ones:

- **`DB_HOST` has no default.** A default such as `localhost` lets a misconfigured pod start and fail in confusing ways, or worse, connect to the wrong database. A missing value should stop the process at startup with a clear message.
- **`DB_PASSWORD` as a file**, because it rotates: with a file, new connections can use the new password without restarting pods. An environment variable would need a rolling restart for every rotation, and environment variables also leak more easily (crash dumps, `/proc/<pid>/environ`, debug endpoints that print the environment).
- **The key isn't sensitive, but it belongs with the certificate.** Both TLS values go in one Secret so they change together; a mismatched certificate and key fail at startup. Files, because they're renewed and the server can reload them.
- **`LOG_LEVEL` as a file** so you can turn on debug logging during an incident without restarting the pods you're trying to observe.
- **Feature switches** that change often or per user belong in a feature-flag service; a ConfigMap is fine for a simple on/off that changes rarely. Either way, the default is off: the old, tested path.
