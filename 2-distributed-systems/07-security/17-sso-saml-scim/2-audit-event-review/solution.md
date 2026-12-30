Problems:

- **A secret in the log**: the SCIM token is now readable by everyone who can read or export the audit log, and by their SIEM. Rotate that token. Never log request bodies.
- **No tenant**, so the event can't be scoped, and an export could leak across tenants.
- **Actor is an email**: emails change and get reused. Record a stable id and type (user, API key, SCIM, support staff), plus the email as display text.
- **"Updated settings" isn't an action**: use a stable machine-readable name, such as `sso.config.update`, that customers can filter and alert on.
- **No target, no result, no request id**: which configuration, did it succeed, and which trace shows the rest.
- **No sequence or hash** for ordering and tamper evidence.

```json
{
  "seq": 1842,
  "tenant": "t_acme",
  "at": "2026-12-30T10:15:02.418Z",
  "actor": {"type": "user", "id": "u_51c9", "display": "carol@acme.com"},
  "action": "sso.config.update",
  "target": {"type": "sso_connection", "id": "sso_03"},
  "changes": ["idp_certificate", "scim_token_rotated"],
  "result": "success",
  "source": {"ip": "203.0.113.7", "user_agent": "Mozilla/5.0 ..."},
  "request_id": "req_8c2e",
  "prev_hash": "9a41...",
  "hash": "c07d..."
}
```

`changes` names the fields that changed, not their values; for a certificate, a fingerprint is safe to include.
