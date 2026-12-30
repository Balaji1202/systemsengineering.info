The diagram has: the tenant admin (actor), the API, the export worker, Postgres, the storage bucket, the email provider (a third party), and the person who eventually clicks the link (an actor, who may not be the admin). Trust boundaries sit between the internet and the API, between our network and the email provider, and between our network and the storage bucket's public download endpoint.

Some threats, by STRIDE letter:

| # | Threat | Likelihood | Impact |
|---|---|---|---|
| S1 | Anyone who gets the link (forwarded email, a log, a chat paste) downloads the export: the link *is* the credential | High | High |
| S2 | A user of tenant A starts an export with `tenant_id=B` in the body | Medium | High |
| T1 | The export file is replaced in the bucket before download | Low | Medium |
| R1 | Nobody can tell who exported the data and when | Medium | Medium |
| I1 | The export worker's query forgets the tenant filter and includes other tenants' rows | Medium | High |
| I2 | The bucket or prefix is publicly listable | Low | High |
| I3 | The link appears in access logs and analytics as a URL parameter | Medium | Medium |
| D1 | Someone starts thousands of exports, each scanning the whole table | Medium | Medium |
| E1 | A regular user (not an admin) starts an export because only the UI hides the button | High | High |

A reasonable top three and their responses:

- **S1 (link as credential):** use short-lived signed URLs (minutes, not seven days); make the email link go to the app, which checks the session and then redirects to a fresh signed URL. Test: an expired signed URL returns 403; the app link without a session redirects to login.
- **E1 and S2 (authorization):** require the admin role on `POST /exports` in the server; take the tenant from the verified token, never from the body. Test: the authorization matrix (anonymous, member, admin, admin of another tenant) against the endpoint; a body with another `tenant_id` is ignored.
- **I1 (cross-tenant rows):** the worker's query filters by tenant in SQL (or uses row-level security, see [authentication and authorization](info:authn-authz)). Test: seed two tenants, export one, assert no row of the other appears.

R1 deserves an audit log entry (actor, tenant, time, row count) even though it isn't in the top three; it's cheap.
