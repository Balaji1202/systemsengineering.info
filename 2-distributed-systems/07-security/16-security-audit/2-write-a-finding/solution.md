**F-03: Exports of other tenants are readable by any authenticated user**

- **Severity**: High. Any user of any tenant can download another tenant's full job history; it needs only a login, and export ids are sequential.
- **Where**: `GET /exports/{id}` in `ExportController`; the lookup is `SELECT * FROM exports WHERE id = ?` with no tenant condition.
- **Reproduction**:
  1. Log in as `alice@acme.test` (tenant `acme`) and take the access token.
  2. `curl -H "Authorization: Bearer $ALICE" https://staging.jobs.example/exports/9001`
  3. Response: `200` with a download URL for `globex`'s export (screenshot and response body attached, with the link redacted).
  4. Ids are sequential: `9000` and `9002` also returned other tenants' exports.
- **Impact**: disclosure of every tenant's job payloads, which include customer email addresses.
- **Fix**: add `AND tenant_id = ?` with the tenant from the verified token, return `404` when no row matches, and add the endpoint to the authorization matrix test. Consider row-level security on `exports` as a second layer.
- **Owner / deadline**: exports team, before the next release; the download links already issued should be invalidated after the fix.
- **Status**: open. Retest with the same steps once fixed.

A reader who wasn't in the room can reproduce it, judge it, and fix it from this alone; that's the bar.
