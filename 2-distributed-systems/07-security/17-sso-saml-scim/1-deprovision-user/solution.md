First check the SCIM token's tenant owns user `7d1f...`; if not, return 404, not 403, so you don't confirm the id exists elsewhere. Then, in one transaction where possible:

1. Set `active = false`. Login, refresh, and every authorization check that loads the user reject from now: **0 s**.
2. Delete the user's sessions in Redis (an index of session ids per user makes this one lookup): **0 s** for the browser.
3. Revoke all refresh token families: no new access tokens: **0 s**.
4. Disable personal API tokens: **0 s**.
5. Cancel pending invitations, and decide what happens to scheduled exports (pause and reassign to a tenant admin, never keep sending data to the departed user's address).
6. Write an audit event `user.deactivate`, actor `scim`, with the request id.

The JWT access token is the gap: it stays valid until it expires, up to **15 minutes**, unless the API checks `active` (or a revocation list) on each request. Many apps accept 15 minutes; checking the user on sensitive actions such as exports and admin changes closes most of it.

If only two steps: `active = false` checked at login, refresh *and* in the API, plus deleting sessions. With the API check, remaining access is near zero; without it, the worst case is the access token's lifetime.
