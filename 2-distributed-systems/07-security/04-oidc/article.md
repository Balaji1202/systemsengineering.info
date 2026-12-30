# OpenID Connect

After "Sign in with Google" you show the user's name and avatar. Where did they come from? Not from OAuth itself, which only [delegates access](info:oauth-pkce). They came from **OpenID Connect** (OIDC), a thin identity layer on top of OAuth 2 that standardizes *authentication*: it tells your application **who the user is**, in a format every provider shares.

## What OIDC adds

- A scope, **`openid`**, that asks for identity as well as access.
- An **ID token**: a signed JWT that states who authenticated, when, how, and for which client.
- A **UserInfo endpoint** that returns more profile claims when called with the access token.
- The **discovery document** at `/.well-known/openid-configuration`, which you fetched in the last article. Its `jwks_uri` points at the provider's public signing keys.
- **Standard claims**: `sub`, `name`, `email`, `email_verified`, `picture` and more.

## Two tokens, two audiences

In the [PKCE walkthrough](info:oauth-pkce), Keycloak returned both an access token and an ID token. Decode both payloads with `jwt_payload` from that walkthrough and put the interesting claims side by side:

```
access_token                                    id_token
"iss": "http://localhost:8180/realms/lab"       "iss": "http://localhost:8180/realms/lab"
"aud": ["orders-api", "account"]                "aud": "spa"
"sub": "44412f68-a985-4102-87ab-b7fa0b050669"   "sub": "44412f68-a985-4102-87ab-b7fa0b050669"
"typ": "Bearer"                                 "typ": "ID"
"azp": "spa"                                    "azp": "spa"
"scope": "openid profile email orders:read"     "nonce": "dVMMqhnUMMw40ISgsSXgvA"
"exp": 1798604336                               "at_hash": "yfsWZtGTbPzSghBmSyCK2g"
                                                "exp": 1798604336
```

(The `orders-api` audience is there because the walkthrough attached an audience mapper to the `orders:read` scope; without one, Keycloak's access tokens name only its own `account` service.)

Same issuer, same user, but different **audiences**, and that's the whole difference:

| | ID token | Access token |
|---|---|---|
| Purpose | Tells the **client** who logged in, and how | Lets the client call an **API** |
| Audience (`aud`) | The client (`spa`) | The API (`orders-api`) |
| Who reads it | The client application | The resource server |
| Send it to APIs? | **No** | Yes, as `Authorization: Bearer` |
| Format | Always a JWT | A JWT or an opaque string |

Two rules follow. **Never send an ID token to an API as a credential**: it was issued to the client, and an API that accepts it would accept a token meant for someone else. And **never use an access token as proof of who logged in**: it may not even be a JWT, and its audience isn't you.

## The claims worth knowing

- **`iss`**: who issued and signed the token. Must be exactly the provider you trust.
- **`sub`**: the user's **stable, unique** id *at that issuer*. Use the pair `(iss, sub)` as your key for the user, never the email.
- **`aud`**: who the token is for. For an ID token, your client id.
- **`exp`, `iat`, `nbf`**: expiry, issued-at, and not-before times, in seconds since the epoch.
- **`nonce`**: the random value the client sent in the authorization request, echoed back. It ties the token to *this* login attempt, so a token captured from another session can't be replayed into yours.
- **`auth_time`, `acr`, `amr`**: when and how the user authenticated (password, MFA). Useful for "confirm your password again before changing your email".
- **`email_verified`**: whether the provider checked that the user controls the address.

## What a client must verify

Before trusting an ID token, check:

1. The **signature**, with the issuer's public key from its JWKS. Choose the algorithm yourself; never let the token's header choose it.
2. **`iss`** equals the expected issuer exactly.
3. **`aud`** contains your client id.
4. **`exp`** is in the future, allowing a small clock skew.
5. **`nonce`** equals the value you sent.

If you received the ID token directly from the token endpoint over TLS, as our walkthrough did, the TLS connection already authenticates the provider, which is one reason the code flow is safer than flows that pass ID tokens through the browser. Verify anyway; it costs microseconds.

Use a maintained library rather than hand-written parsing. Here's the check with **Nimbus JOSE + JWT**, the library [JWT validation](info:jwt-validation) uses in depth. For a single-file program, put its jar (`nimbus-jose-jwt-10.11.1.jar` from Maven Central) in `lib` next to the PostgreSQL driver; in a Maven project, add the dependency:

```xml
<dependency>
    <groupId>com.nimbusds</groupId>
    <artifactId>nimbus-jose-jwt</artifactId>
    <version>10.11.1</version>
</dependency>
```

```java
import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.jwk.source.JWKSourceBuilder;
import com.nimbusds.jose.proc.JWSVerificationKeySelector;
import com.nimbusds.jose.proc.SecurityContext;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.proc.DefaultJWTClaimsVerifier;
import com.nimbusds.jwt.proc.DefaultJWTProcessor;

import java.net.URI;
import java.util.Set;

public class IdTokenCheck {
    static final String ISSUER = System.getenv().getOrDefault("ISSUER", "http://localhost:8180/realms/lab");
    static final String CLIENT_ID = "spa";

    // returns the user key, or throws if the ID token must not be trusted
    static String verify(String idToken, String expectedNonce) throws Exception {
        var keys = JWKSourceBuilder.<SecurityContext>create(
                URI.create(ISSUER + "/protocol/openid-connect/certs").toURL()).build();
        var proc = new DefaultJWTProcessor<SecurityContext>();
        proc.setJWSKeySelector(new JWSVerificationKeySelector<>(JWSAlgorithm.RS256, keys));
        proc.setJWTClaimsSetVerifier(new DefaultJWTClaimsVerifier<>(
                CLIENT_ID,                                           // aud: this client, not an API
                new JWTClaimsSet.Builder()
                        .issuer(ISSUER)
                        .claim("nonce", expectedNonce)               // the value we sent
                        .build(),
                Set.of("sub", "exp", "iat")));
        JWTClaimsSet c = proc.process(idToken, null);
        return c.getIssuer() + " | " + c.getSubject();               // (iss, sub): the stable user key
    }

    public static void main(String[] args) throws Exception {
        String idToken = args[0], nonce = args[1];
        try {
            System.out.println("user key: " + verify(idToken, nonce));
        } catch (Exception e) {
            System.out.println("rejected: " + e.getMessage());
        }
    }
}
```

Log in again with `PkceLogin` (tokens expire after five minutes). Copy the `id_token` and `access_token` values from its output, and the `nonce=...` value from the authorization URL it printed, into shell variables `ID_TOKEN`, `ACCESS_TOKEN` and `NONCE`. Then run the check three times: with the ID token and the nonce from that login, with the ID token and a different nonce, and with the *access token* pretending to be an ID token:

```bash
java -cp 'lib/*' IdTokenCheck.java "$ID_TOKEN" "$NONCE"
java -cp 'lib/*' IdTokenCheck.java "$ID_TOKEN" some-other-nonce
java -cp 'lib/*' IdTokenCheck.java "$ACCESS_TOKEN" "$NONCE"
```

```
user key: http://localhost:8180/realms/lab | 44412f68-a985-4102-87ab-b7fa0b050669
rejected: JWT nonce claim value rejected
rejected: JWT aud claim rejected
```

The access token is properly signed by the same issuer, and it's still refused, because its audience isn't `spa`. That's the audience rule doing its job.

## Account linking and the email trap

A classic account-takeover bug: your app supports "Sign in with Google" and "Sign in with SomeOtherProvider". Both return `email: alice@example.com`, so you merge them into one account. If the second provider doesn't verify that the person controls that address, an attacker registers there with Alice's email, signs in to your app, and **lands in Alice's account**.

The rules that prevent it:

- Identify a person by `(iss, sub)`. The email is a profile attribute that can change or be reassigned.
- Link a second identity to an account only after the user, signed in to the first, proves control of the second.
- Trust `email_verified` only from providers you know verify email, and never merge on an unverified address.

## After login: your own session

The ID token is a one-time statement about a login that just happened. After validating it, **create your own session**: a server-side session or a short-lived token of your own, as [the next article](info:sessions-csrf) describes. Don't keep using the ID token as a session credential.

Logout needs thought too. Clearing your session cookie doesn't end the user's session at the identity provider; the next "Sign in" may succeed without a password prompt. OIDC defines logout mechanisms (RP-initiated, front-channel and back-channel logout) for ending both; which ones you need depends on how shared the devices are and how sensitive the app is. Enterprise customers add their own expectations, such as SAML and automatic deprovisioning; [enterprise identity](info:sso-saml-scim) covers them.

## Summary

- OpenID Connect adds identity to OAuth: the `openid` scope, a signed **ID token**, a UserInfo endpoint, discovery, and standard claims.
- The ID token's audience is the client; the access token's audience is the API. Never send ID tokens to APIs or treat access tokens as login proof.
- Verify the signature (with an algorithm you chose), `iss`, `aud`, `exp` and `nonce`, using a maintained library.
- Key users by `(iss, sub)`, never by email; link identities only after proof of control, and never on an unverified email.
- After validating the ID token, create your own session, and decide what logout must end.
