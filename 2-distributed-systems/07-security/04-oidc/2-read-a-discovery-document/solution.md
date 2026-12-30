At the time of writing, the relevant parts were:

```
issuer = https://accounts.google.com
token_endpoint = https://oauth2.googleapis.com/token
jwks_uri = https://www.googleapis.com/oauth2/v3/certs
id_token_signing_alg_values_supported = ['RS256']
code_challenge_methods_supported = ['plain', 'S256']
response_types_supported = ['code', 'token', 'id_token', 'code token', 'code id_token', 'token id_token', 'code token id_token', 'none']
```

and the JWKS held two RSA keys with `alg` `RS256`. Your values may differ.

1. Exactly `https://accounts.google.com`. Compare the whole string.
2. Only `RS256`, so allow exactly that. Pin the algorithm in your configuration; don't read it from the token.
3. More than one key means rotation: Google publishes the next key before signing with it and keeps the previous one until tokens signed with it have expired. Your verifier picks the key by the token's `kid`, from this trusted set only. [JWT validation](info:jwt-validation) covers caching and refreshing the set.
4. No. A provider supports old response types for old clients. `token` and `id_token` without `code` are the implicit flow; use `code` with PKCE (`S256`, never `plain`).
