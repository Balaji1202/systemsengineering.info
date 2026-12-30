1. **Rotate now** (on-call engineer, within minutes): create a new password using the dual-role procedure from the article, update the secrets manager, roll the services, then disable the old login. Don't wait for the investigation; the password has been public for 25 minutes, and bots scan public pushes continuously.
2. **Look for use of the old credential** (on-call plus security): database connection logs since 13:40 for connections from unknown addresses, unusual queries, or data volume. Save the evidence before logs rotate.
3. **Contain anything it touched**: if there's sign of use, treat it as a breach: isolate, check for persistence (new roles, changed grants), and follow the incident process ([runbooks and on-call](info:runbooks-on-call)).
4. **Clean the repository** (the developer, after step 1): remove the secret from history if you want to, and ask the hosting platform to purge cached views. This is hygiene; it doesn't make the old password safe again.
5. **Fix the cause** (the team, in the postmortem): why was a production password on a developer's machine at all? Add secret scanning in CI and push protection, and move the service to short-lived or dynamic database credentials so the next leak expires on its own.

The order matters: rotation first, because everything else takes longer than an attacker needs.
