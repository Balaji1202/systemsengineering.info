importance: 3

---

# Read a real discovery document

Fetch Google's discovery document from `https://accounts.google.com/.well-known/openid-configuration` and its JWKS from the `jwks_uri` it lists.

1. What issuer must a Google ID token carry?
2. Which signing algorithms does Google use for ID tokens, so which should your verifier allow?
3. How many keys are in the JWKS, and why more than one?
4. `response_types_supported` still lists `token` and `id_token`. Does that mean you should use them?
