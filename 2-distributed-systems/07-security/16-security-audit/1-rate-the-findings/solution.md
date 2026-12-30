| # | Severity | Reasoning |
|---|---|---|
| 4 | **Critical** | Remote and unauthenticated in effect: anyone can write a token for any user, including admins. Fix first. |
| 1 | **High** | Any authenticated user reads other tenants' data; it needs an account, which is usually trivial to get. If sign-up is open, argue for critical. |
| 6 | **High** (in a multi-tenant sandbox) | One run can exhaust the host's memory and take down other tenants' runs; also a sign that other limits may be silently missing. Re-run the whole attack suite. |
| 3 | **Medium** | Not exploitable alone, but it turns any SQL injection or compromised credential into data destruction; cheap to fix with a separate role. |
| 2 | **Medium** or **low** | Leaks internal structure and traffic patterns, helps reconnaissance; no data or control. Medium if labels include tenant names or ids. |
| 5 | **Low** | Hardening against a compromised subdomain; the important attributes are already set. |

Fix order: 4, 1, 6, then 3, 2, 5. Reasonable people will move 6 and 1 around; what matters is that the reasoning is written down, so the order can be challenged.
