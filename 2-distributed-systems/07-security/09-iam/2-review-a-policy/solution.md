In the evaluator's terms:

```java
var exportJob = List.of(
        new Statement(Effect.ALLOW, List.of("s3:PutObject"),
                List.of("arn:aws:s3:::order-exports/reports/*"), Map.of()),
        new Statement(Effect.DENY, List.of("s3:*"),
                List.of("arn:aws:s3:::order-exports/reports/legal-hold/*"), Map.of()));
```

Requests and expected decisions:

| Request | Expected |
|---|---|
| `s3:PutObject order-exports/reports/2026-12-30.csv` | ALLOW |
| `s3:GetObject order-exports/reports/2026-12-29.csv` | DENY (implicit): the job writes, it doesn't read |
| `s3:PutObject order-exports/reports/legal-hold/case-9.csv` | DENY (explicit) |
| `s3:DeleteObject order-exports/reports/2026-12-29.csv` | DENY (implicit) |

Only `PutObject`: if the job later needs to read (to resume a partial export, say), add `GetObject` on the same prefix then, with the reason in the commit message. The explicit deny matters even though the allow doesn't cover deletes: it protects legal-hold files from *any* future policy attached to this role.
