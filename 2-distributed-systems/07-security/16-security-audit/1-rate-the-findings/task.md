importance: 4

---

# Rate the findings

An audit of the jobs service found these. Give each a severity (critical, high, medium, low) with one sentence of reasoning, and order them for fixing.

1. `GET /jobs/{id}` returns jobs of other tenants to any logged-in user.
2. The `/metrics` endpoint is reachable from the internet without authentication and shows request counts per endpoint.
3. The API's database user owns the tables and can drop them.
4. The JWT validator accepts tokens with `alg: none`.
5. Session cookies lack the `__Host-` prefix but have `HttpOnly`, `Secure` and `SameSite=Lax`.
6. The sandbox's memory limit is set, but a typo in the configuration means it isn't applied.
