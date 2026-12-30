# Connecting to customers' SaaS tools

Your SaaS product becomes far more useful when it plugs into the tools your customers already use: post a summary to their Slack, read files from their Google Drive, update a deal in their Salesforce-style CRM. For AI features this is often the whole point: an assistant that can search a customer's documents and act in their tools needs access to those tools.

"Sign in with Google" ends when the user is logged in; the tokens are used for a moment and thrown away. A **connection** to a customer's tool is different. A user clicks "Connect Slack" once, and your servers then hold tokens for that tenant for months, used by background jobs and agents long after the user closed the tab. Those tokens are some of the most sensitive data you store: each one is a key to a customer's systems.

This article covers the flow that gets the tokens, how to store them, how to keep them fresh without breaking them, and what happens when a customer disconnects. It builds on [OAuth 2.0 with PKCE](info:oauth-pkce), which explains the authorization code flow itself, and on [tenant isolation](info:tenant-isolation).

## The connect flow

The flow is the authorization code flow with PKCE, with your **server** as the OAuth client:

1. An admin at Acme clicks "Connect Slack" in your settings page. Your server creates a random `state` and a PKCE `code_verifier`, and stores them in a short-lived row together with **who started the flow**: tenant Acme, user Dana, provider Slack.
2. The browser is redirected to the provider's authorization page with your client id, the requested scopes, the `state` and the `code_challenge`.
3. Dana approves. The provider redirects back to your callback URL with a `code` and the `state`.
4. Your server looks up the `state`, checks that it hasn't expired or been used, and that it belongs to the user whose session is making this request. It deletes it so it can't be replayed.
5. The server exchanges the `code`, the `code_verifier` and its client secret for an access token and, usually, a refresh token.
6. It asks the provider who the tokens belong to (the Slack workspace id, the Google account, the CRM org id) and saves the connection.

Step 4 is where multi-tenancy bites. The tenant the tokens are saved under must come from your stored `state` row, never from anything in the callback URL. Otherwise an attacker can start a flow with *their own* Slack workspace and trick an Acme admin's browser into completing it, and Acme's data starts flowing into the attacker's workspace. Binding `state` to the session that started the flow prevents that.

```smart header="PKCE on the server too"
Your server is a confidential client: it has a client secret, which a browser app can't keep. PKCE is still worth using. The OAuth security best current practice (RFC 9700) recommends it for confidential clients as well, because it stops a stolen authorization code from being redeemed by anyone who didn't start the flow.
```

Recording the external account id (step 6) lets you:

- route incoming events: a webhook that says "workspace T0123 posted a message" must find the right tenant ([webhooks](info:webhooks));
- notice when a reconnect authorizes a *different* workspace than before, which should start a fresh connection rather than mix two workspaces' data;
- stop the same workspace from being connected to two of your tenants, if your product shouldn't allow it.

## The connection record

One row per connection:

```sql
CREATE TABLE integration_connections (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id        uuid   NOT NULL,
    user_id          text,                  -- null for a tenant-wide (bot) connection
    provider         text   NOT NULL,       -- 'slack', 'google', 'crm'
    external_account text   NOT NULL,       -- workspace id, account email, org id
    granted_scopes   text[] NOT NULL,
    access_token     bytea  NOT NULL,       -- encrypted, see below
    refresh_token    bytea,                 -- encrypted; some providers don't issue one
    expires_at       timestamptz,
    status           text   NOT NULL DEFAULT 'active'
                     CHECK (status IN ('active', 'needs_reauth', 'revoked')),
    connected_by     text   NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, provider, external_account, user_id)
);
```

It has `tenant_id` and lives under the same [row-level security](info:tenant-isolation#row-level-security) as everything else.

Notice `user_id`. There are two kinds of connection, and you'll often need both:

- **Tenant-wide**: installed once by an admin, acting as an app or bot in the customer's workspace. Good for posting notifications or reading a shared channel.
- **Per-user**: each user connects their own account. Needed whenever the integration should see exactly what *that user* can see. An assistant that searches Google Drive must use the asking user's token, or it will happily summarize documents the user was never shared on. This is the same rule as [retrieval access control](info:retrieval-access-control): the user's identity is the boundary, and a shared high-privilege token erases it.

## Scopes are your blast radius

A token can do whatever its scopes allow, for as long as it's valid. If it leaks, or an agent holding it is talked into something by a [prompt injection](https://balaji1202.github.io/aiengineering.info/prompt-injection.html), the scopes are the limit of the damage. So treat scope selection as security design, not a form you fill in once:

- **Ask for the narrowest scopes** that the features in use need. Read-only where you only read. A summarization feature doesn't need permission to delete files.
- **Ask incrementally.** Connect with read scopes; when a customer turns on a feature that writes ("let the assistant create CRM tasks"), send them through the flow again for the extra scope. Several providers support adding scopes to an existing grant.
- **Store what was granted, not what you asked for.** Users and admins can approve fewer scopes than you requested, and the token response says what was granted. Check `granted_scopes` before calling a feature, and show "this feature needs the write permission, reconnect to grant it" instead of a mysterious 403.
- **Split by risk.** If a feature needs a dangerous scope, consider a separate connection (or a separate OAuth app) for it, so the everyday token stays small. See [least privilege](https://balaji1202.github.io/aiengineering.info/least-privilege.html) for the agent side of this.

## Storing tokens: envelope encryption

Tokens go into the database encrypted, because databases leak in boring ways: a backup in the wrong bucket, a support engineer's query, a log of a failed `INSERT`. A ciphertext in any of those places is useless without the key.

The usual design is **envelope encryption**, introduced in [secrets management](info:secrets-management):

![A KMS key wraps per-tenant data keys, which encrypt the tokens](saas-oauth-tokens-envelope.svg)

- A **key-encryption key** (KEK) lives in a key management service (KMS). It never leaves; you ask the KMS to encrypt or decrypt small things with it.
- Each tenant has a **data key** (DEK). You store it only in *wrapped* form: encrypted by the KEK.
- Tokens are encrypted locally with the tenant's data key, using an authenticated cipher (AES-GCM).

Per-tenant data keys buy two things. One tenant's key unlocks only that tenant's tokens. And deleting a tenant's wrapped data key makes all its ciphertexts unreadable at once, including copies in backups, which is a clean way to finish offboarding.

Here it is with `javax.crypto`. An environment variable stands in for the KMS:

```java
import javax.crypto.*;
import javax.crypto.spec.*;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.*;

public class TokenVault {
    static final SecureRandom RANDOM = new SecureRandom();

    record Sealed(byte[] iv, byte[] ciphertext) {}

    static Sealed seal(SecretKey key, byte[] plaintext, String aad) throws Exception {
        byte[] iv = new byte[12];                         // 96-bit nonce, fresh every time
        RANDOM.nextBytes(iv);
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.ENCRYPT_MODE, key, new GCMParameterSpec(128, iv));
        c.updateAAD(aad.getBytes(StandardCharsets.UTF_8));
        return new Sealed(iv, c.doFinal(plaintext));
    }

    static byte[] open(SecretKey key, Sealed s, String aad) throws Exception {
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.DECRYPT_MODE, key, new GCMParameterSpec(128, s.iv()));
        c.updateAAD(aad.getBytes(StandardCharsets.UTF_8));
        return c.doFinal(s.ciphertext());                 // throws if key, data or AAD differ
    }

    public static void main(String[] args) throws Exception {
        // The key-encryption key. In production it lives in a KMS and never leaves it.
        byte[] kekBytes = Base64.getDecoder().decode(System.getenv("TOKEN_KEK"));
        SecretKey kek = new SecretKeySpec(kekBytes, "AES");

        // One data key per tenant, stored only in wrapped (encrypted) form.
        String tenant = "acme";
        KeyGenerator gen = KeyGenerator.getInstance("AES");
        gen.init(256);
        SecretKey dek = gen.generateKey();
        Sealed wrappedDek = seal(kek, dek.getEncoded(), "dek:" + tenant);

        // Encrypt a refresh token, bound to its tenant, provider and connection.
        String aad = "tenant=acme;provider=slack;connection=42";
        Sealed token = seal(dek, "rt-acme-slack-example".getBytes(StandardCharsets.UTF_8), aad);
        System.out.println("wrapped DEK: " + wrappedDek.ciphertext().length + " bytes");
        System.out.println("token:       " + Base64.getEncoder().encodeToString(token.ciphertext()));

        // Later, in a worker: unwrap the data key, then decrypt the token.
        SecretKey unwrapped = new SecretKeySpec(open(kek, wrappedDek, "dek:" + tenant), "AES");
        System.out.println("decrypted:   " + new String(open(unwrapped, token, aad), StandardCharsets.UTF_8));

        // The same ciphertext, copied onto another tenant's connection row.
        try {
            open(unwrapped, token, "tenant=globex;provider=slack;connection=77");
        } catch (AEADBadTagException e) {
            System.out.println("moved to globex: " + e.getMessage());
        }
    }
}
```

```
wrapped DEK: 48 bytes
token:       b8YnbD8EpNhw3rPbbALIfSWGZgP/BxnxXfDNj4W2mJjQPHPS+A==
decrypted:   rt-acme-slack-example
moved to globex: Tag mismatch
```

Run it with `TOKEN_KEK=$(openssl rand -base64 32) java TokenVault.java`. The ciphertext differs on every run because the nonce is random.

The interesting line is the last one. AES-GCM takes **additional authenticated data** (AAD): bytes that aren't encrypted but must match exactly at decryption. Putting the tenant, provider and connection id in the AAD binds the ciphertext to its row. Someone who can write to the table (a bug, an attacker with SQL injection) can't copy Acme's encrypted token onto a Globex connection and have your code decrypt and use it.

```warn header="Tokens in logs"
The usual leak isn't the database; it's a log line. An HTTP client debug log prints the `Authorization` header, an exception message includes the token-endpoint response, a trace attribute records the request. Redact `Authorization`, `access_token` and `refresh_token` in your logging setup, and test that the redaction works.
```

In production, the KMS call to unwrap a data key is a network round trip and is rate-limited and billed. Cache the unwrapped data key in memory for a few minutes per tenant, never on disk.

## Refreshing tokens

Access tokens are short-lived, commonly an hour (each provider sets its own lifetime and reports it as `expires_in`). The refresh token gets a new one. Refresh **before** expiry, with a margin of a few minutes, so that a request doesn't start with a token that expires mid-flight.

Many providers **rotate** refresh tokens: each refresh returns a new refresh token and invalidates the old one. Some go further and revoke the whole grant when an already-used refresh token is presented, on the theory that it was stolen. Rotation is good security, and it turns a harmless race into a broken integration.

### Two workers refresh at once

Two workers need Acme's Slack token at the same moment, and both see that it's about to expire. Both read refresh token `r1` and call the provider. The first gets new tokens and `r2`; `r1` is now invalid. The second presents `r1` and gets `invalid_grant`. Depending on the provider, that either fails one job or revokes the connection outright.

The program below reproduces this against Postgres with a fake provider that rotates refresh tokens. The naive version reads, refreshes and writes with no coordination. The locked version takes a row lock with `SELECT ... FOR UPDATE`, so the second worker waits, then **re-checks** the expiry and finds a fresh token:

```java
import java.sql.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;

public class RefreshRace {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/saas");

    // A fake provider that rotates refresh tokens: each one works exactly once.
    static class FakeProvider {
        private final Set<String> validRefreshTokens = ConcurrentHashMap.newKeySet();
        private final AtomicInteger counter = new AtomicInteger();

        record Tokens(String access, String refresh, int expiresIn) {}

        Tokens refresh(String refreshToken) throws Exception {
            Thread.sleep(100);                                   // the network round trip
            if (!validRefreshTokens.remove(refreshToken)) {
                throw new IllegalStateException("invalid_grant");
            }
            int n = counter.incrementAndGet();
            String next = "r" + (n + 1);
            validRefreshTokens.add(next);
            return new Tokens("a" + (n + 1), next, 3600);
        }
    }

    static final FakeProvider provider = new FakeProvider();

    static Connection connect() throws SQLException {
        return DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"));
    }

    // Naive: read, refresh if expiring, write back. No coordination.
    static String accessTokenNaive(long id) throws Exception {
        try (Connection c = connect()) {
            var ps = c.prepareStatement("""
                SELECT access_token, refresh_token, expires_at < now() + interval '5 minutes'
                FROM oauth_connections WHERE id = ?""");
            ps.setLong(1, id);
            var rs = ps.executeQuery();
            rs.next();
            if (!rs.getBoolean(3)) return rs.getString(1);
            return refreshAndSave(c, id, rs.getString(2));
        }
    }

    // Locked: one refresher per connection; the others wait, then re-check.
    static String accessTokenLocked(long id) throws Exception {
        try (Connection c = connect()) {
            c.setAutoCommit(false);
            var ps = c.prepareStatement("""
                SELECT access_token, refresh_token, expires_at < now() + interval '5 minutes'
                FROM oauth_connections WHERE id = ? FOR UPDATE""");
            ps.setLong(1, id);
            var rs = ps.executeQuery();
            rs.next();
            String token = rs.getBoolean(3) ? refreshAndSave(c, id, rs.getString(2)) : rs.getString(1);
            c.commit();
            return token;
        }
    }

    static String refreshAndSave(Connection c, long id, String refreshToken) throws Exception {
        FakeProvider.Tokens t;
        try {
            t = provider.refresh(refreshToken);
        } catch (IllegalStateException e) {
            try (var up = c.prepareStatement(
                    "UPDATE oauth_connections SET status = 'needs_reauth' WHERE id = ?")) {
                up.setLong(1, id);
                up.executeUpdate();
            }
            throw e;
        }
        try (var up = c.prepareStatement("""
                UPDATE oauth_connections
                SET access_token = ?, refresh_token = ?,
                    expires_at = now() + make_interval(secs => ?), status = 'active'
                WHERE id = ?""")) {
            up.setString(1, t.access());
            up.setString(2, t.refresh());
            up.setInt(3, t.expiresIn());
            up.setLong(4, id);
            up.executeUpdate();
        }
        return t.access();
    }

    interface TokenSource { String get(long id) throws Exception; }

    static void race(String name, TokenSource source) throws Exception {
        try (Connection c = connect(); var st = c.createStatement()) {
            st.execute("DELETE FROM oauth_connections");
            st.execute("""
                INSERT INTO oauth_connections (id, tenant_id, provider, access_token, refresh_token, expires_at)
                VALUES (42, 'acme', 'slack', 'a1', 'r1', now() - interval '1 minute')""");
        }
        provider.validRefreshTokens.clear();
        provider.validRefreshTokens.add("r1");
        provider.counter.set(0);

        System.out.println(name + ":");
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int worker = 1; worker <= 2; worker++) {
                int w = worker;
                pool.submit(() -> {
                    try {
                        System.out.println("  worker " + w + " got " + source.get(42));
                    } catch (Exception e) {
                        System.out.println("  worker " + w + " failed: " + e.getMessage());
                    }
                });
            }
        }
        try (Connection c = connect(); var st = c.createStatement();
             var rs = st.executeQuery("SELECT status, refresh_token FROM oauth_connections WHERE id = 42")) {
            rs.next();
            System.out.println("  connection status=" + rs.getString(1) + " refresh_token=" + rs.getString(2));
        }
    }

    public static void main(String[] args) throws Exception {
        race("naive", RefreshRace::accessTokenNaive);
        race("locked", RefreshRace::accessTokenLocked);
    }
}
```

It needs this table in the `saas` database from [tenant isolation](info:tenant-isolation):

```sql
CREATE TABLE oauth_connections (
    id bigint PRIMARY KEY, tenant_id text NOT NULL, provider text NOT NULL,
    access_token text, refresh_token text NOT NULL,     -- plaintext only in this demo
    expires_at timestamptz NOT NULL, status text NOT NULL DEFAULT 'active');
```

Run it with the PostgreSQL driver (`org.postgresql:postgresql:42.7.15`) on the class path. It connects as `postgres`, so `PGPASSWORD` is the `postgres` password from [setup](info:setup), not `tenant_app`'s:

```bash
java -cp 'lib/*' RefreshRace.java
```

A typical run:

```
naive:
  worker 1 failed: invalid_grant
  worker 2 got a2
  connection status=active refresh_token=r2
locked:
  worker 2 got a2
  worker 1 got a2
  connection status=active refresh_token=r2
```

In the naive run, one worker failed, and which one is random. The loser also wrote `needs_reauth`; here the winner's write landed last, so the status ended `active`. In other runs the order flips, and a good connection is marked broken: a "please reconnect Slack" email to a customer who did nothing wrong. In the locked run, both workers got the same new token and the provider saw one refresh.

This is the pattern from [locks](info:locks-deadlocks): lock, re-check, act. An in-process lock isn't enough, because your workers run on several machines; the database row is the one place they all share. The lock is held during an HTTP call, so give that call a short timeout. If that starts to matter, move refreshes to one scheduled refresher job and let everyone else only read.

### Transient and permanent errors

When a refresh fails, the error decides what happens next:

- **Network error, timeout, 5xx, 429**: transient. Retry with backoff ([reliability patterns](info:reliability-patterns)); the connection is fine.
- **`invalid_grant`** (the refresh token is expired, revoked or already used): permanent. Mark the connection `needs_reauth`, stop the jobs that use it, and tell someone.
- **A 401 from the API with a token you believe is valid**: refresh once and retry. If the fresh token also gets a 401, treat it as revoked.

Don't mark a connection broken on a transient error. A provider's five-minute outage shouldn't become a thousand customers clicking "reconnect".

## Revocation and reconnect

Connections end in two ways.

**The customer disconnects in your product.** Delete the tokens, and also revoke them at the provider: many providers offer a revocation endpoint (standardized as RFC 7009), so the token is dead even if a copy survived somewhere. Stop the sync jobs, and decide with the customer what happens to data already imported.

**The customer removes your app on their side**, or an admin revokes it, or the user who connected leaves the company and their account is deactivated. Some providers tell you with an event (Slack, for instance, sends events when an app is uninstalled or its tokens are revoked); with others you find out at the next refresh, as `invalid_grant`. Either way the connection becomes `needs_reauth` or `revoked`.

The reconnect experience decides whether customers fix it or churn:

- **Tell the right person.** The admin who connected it, or any admin, not every user who happens to hit the error. A banner in settings plus one email beats an error on every page.
- **Say what's affected.** "Slack notifications are paused since 2 Dec" is actionable. "Integration error" isn't.
- **Keep the configuration.** Reconnecting should restore the same channels, mappings and settings; keep them on the connection row and only replace the tokens.
- **Check the account.** If the reconnect authorizes a different workspace or org than before, ask before reusing the old configuration.
- **Agents fail clearly.** A tool call on a broken connection returns "The Slack connection needs to be reconnected by an admin", which the agent can pass to the user. It never falls back to another tenant's token or a broader service account.

## Summary

- A connection is a long-lived set of tokens for a tenant (or for one user in a tenant), obtained with the authorization code flow and PKCE.
- Bind the OAuth `state` to the tenant, user and session that started the flow; take the tenant from your stored state, never from the callback.
- Record the external account id, the granted scopes and the connection's status. Use per-user connections when the integration must see only what the user can see.
- Scopes are the blast radius: request the minimum, add more incrementally, and check what was actually granted.
- Encrypt tokens with envelope encryption, per-tenant data keys and AES-GCM with the tenant and connection in the AAD. Keep tokens out of logs.
- Refresh before expiry, and serialize refreshes per connection (lock, re-check, refresh), because rotating refresh tokens turn concurrent refreshes into `invalid_grant`.
- Treat `invalid_grant` as permanent and transient errors as transient; on revocation, pause, tell an admin, and make reconnecting restore everything.
