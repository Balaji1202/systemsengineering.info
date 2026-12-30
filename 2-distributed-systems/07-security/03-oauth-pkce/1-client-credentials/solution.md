Create the client with a service account and every other flow off, then read its generated secret:

```bash
kc create clients -r lab -s clientId=report-job -s publicClient=false -s serviceAccountsEnabled=true \
   -s standardFlowEnabled=false -s directAccessGrantsEnabled=false -i      # prints the id
kc get clients/<id>/client-secret -r lab --fields value --format csv --noquotes
```

Request a token (the secret comes from the environment, not the command history):

```bash
curl -s http://localhost:8180/realms/lab/protocol/openid-connect/token \
  -d grant_type=client_credentials -d client_id=report-job \
  --data-urlencode "client_secret=$REPORT_JOB_SECRET"
```

The response and the decoded payload, shortened:

```
{'access_token': 'eyJhbGciOiJSUzI1...', 'expires_in': 300, 'refresh_expires_in': 0, 'token_type': 'Bearer', 'scope': 'email profile'}
{'iss': 'http://localhost:8180/realms/lab', 'sub': '965c4f0e-02b4-422d-a4cd-b42171e8341c', 'azp': 'report-job', 'aud': 'account', ...}
```

1. The `sub` is Keycloak's **service account user** for the client (`preferred_username` is `service-account-report-job`). `azp`, the authorized party, is the client that asked for the token. The API sees a machine identity, which is exactly what you want in its logs and authorization rules.
2. No refresh token. The client can authenticate itself at any time, so when the access token expires it simply asks for a new one. A refresh token would be one more long-lived credential to protect, for no benefit.
3. The secret belongs in a secrets manager, delivered to the job at runtime ([secrets management](info:secrets-management)), never in code or an image. Better still is no shared secret at all: Keycloak and most providers also accept a client authenticated by a **signed JWT assertion** or by **mutual TLS** ([mutual TLS](info:mtls)), so the only secret is a private key that never leaves the job.

The token's audience is `account` and its scopes are the defaults. Before the orders API accepts it, the client needs an audience mapper or a scope that adds `orders-api`, as the walkthrough's `orders:read` scope will in [JWT validation](info:jwt-validation).
