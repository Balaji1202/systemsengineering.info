deep: true

---

# Enterprise identity: SSO, SCIM and audit logs

This is a deep dive: it extends [OpenID Connect](info:oidc) and [sessions](info:sessions-csrf) to what business customers expect from a B2B product. You can skip it: nothing in the baseline chapters depends on it.

The first time a large company evaluates your product, its security questionnaire asks three things you may not have built: "Do you support SSO with our identity provider?", "Do you support SCIM?", and "Can we see and export an audit log?". They're often deal-breakers, and each is a security feature in its own right: SSO puts the customer's password and MFA policy in charge, SCIM removes access the moment someone leaves, and the audit log answers "who did what" during their incident.

## SSO: SAML and OIDC

**Single sign-on** means your users log in at *their company's* identity provider (Entra ID, Okta, Google Workspace, Ping, a self-hosted Keycloak), and your app trusts its answer. Two protocols carry that answer:

- **OpenID Connect**, from [the OIDC article](info:oidc): JSON, JWTs, the authorization code flow. The natural choice for anything new.
- **SAML 2.0**: an older XML-based standard that enterprise identity teams have run for years. Many customers will ask for it, so B2B products usually support both.

In SAML, your app is the **service provider** (SP) and the customer's system is the **identity provider** (IdP). They exchange **metadata** documents up front: the IdP's signing certificate and login URL, your entity id and **assertion consumer service** (ACS) URL. A login then goes like this:

1. The user tries to use your app. You redirect their browser to the IdP with a SAML `AuthnRequest`, which has an id you remember.
2. The IdP authenticates them (password, MFA, whatever the company requires).
3. The IdP returns an HTML form that auto-POSTs a signed SAML `Response` to your ACS URL through the user's browser. It contains an **assertion**: who the user is (`NameID`), attributes such as email and groups, and conditions.
4. You validate it, then create your own session.

Validation is where SAML goes wrong. Check, at least:

- The **signature**, with the certificate from that tenant's IdP metadata, over the assertion you then actually read.
- **Issuer** is that tenant's IdP; **Audience** is your entity id; **Destination** or **Recipient** is your ACS URL.
- **`NotBefore` and `NotOnOrAfter`**, with small clock skew.
- **`InResponseTo`** matches an `AuthnRequest` you sent and haven't used yet.
- The assertion's id hasn't been seen before (a short replay cache).

```warn header="Don't parse SAML yourself"
XML signatures sign *an element*, and an XML document can contain more than one element that looks like the assertion. **Signature wrapping** attacks move the signed assertion somewhere harmless and insert an unsigned one where naive code reads it; past bugs in widely used libraries also let comments inside `NameID` change which user was logged in, and XML parsers with external entities enabled leak files (XXE). Use a maintained SAML library, such as Spring Security's SAML 2.0 support built on OpenSAML, keep it updated, and test it with forged responses, the way [JWT validation](info:jwt-validation) tested tokens.
```

**IdP-initiated** login, where the user clicks your app's tile in their company portal and the IdP posts an assertion you never asked for, has no `InResponseTo` to check, so it's easier to replay and to use for login CSRF. Support it if customers need it, with short validity and a replay cache, or bounce it into an SP-initiated login.

## Multi-tenant SSO

In a multi-tenant product, each customer brings its own IdP, so SSO configuration is per tenant:

- **Route by verified domain.** When someone types `carol@acme.com`, send them to Acme's IdP. Only after Acme has **proved control of `acme.com`** (a DNS TXT record you asked them to publish), or anyone could configure an IdP claiming that domain and capture its users' logins.
- **Key users by tenant plus the IdP's subject**, as [OpenID Connect](info:oidc) keyed them by `(iss, sub)`, not by email.
- **Enforce SSO** when the tenant asks: once it's on, password logins for that domain stop working, otherwise a departed employee's old password still gets in. Keep a tightly controlled break-glass admin for when the customer's IdP is down.
- **Map groups to roles** from the IdP's group attribute, with deny-by-default for unknown groups.

## SCIM: provisioning and deprovisioning

SSO decides who can log in *now*. It doesn't tell you when someone leaves the company: their sessions, API tokens and pending invitations live on in your app. **SCIM 2.0** (System for Cross-domain Identity Management, RFC 7643 for the schema and RFC 7644 for the protocol) lets the customer's IdP **push** changes to you over a REST API you host, usually at `/scim/v2`:

- `POST /Users` creates a user when they're assigned your app.
- `PATCH /Users/{id}` updates attributes, and **deactivates** them when they leave.
- `GET /Users?filter=userName eq "carol@acme.com"` lets the IdP find existing users, so it doesn't create duplicates.
- `/Groups` does the same for groups and their members.

Deactivation, the request that matters most, looks like this:

```json
PATCH /scim/v2/Users/2819c223-7f76-453a-919d-413861904646
Authorization: Bearer <this tenant's SCIM token>
Content-Type: application/scim+json

{
  "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
  "Operations": [
    { "op": "replace", "value": { "active": false } }
  ]
}
```

When it arrives, "set a flag" isn't enough. **Deprovisioning must end access everywhere, immediately**: mark the user inactive, delete their server-side sessions, revoke their refresh token families, disable their personal API tokens, and record it in the audit log. That's the reason to prefer server-side sessions or short tokens ([sessions](info:sessions-csrf)): a 24-hour JWT would keep a fired employee logged in until tomorrow.

Other things SCIM implementations get wrong:

- **Scope everything to the token's tenant.** The SCIM token identifies the tenant; a `PATCH` must never reach another tenant's user because the id happened to match. It's the [object-level authorization](info:authn-authz) bug in a new place.
- **Treat it as an API with retries.** IdPs retry on errors and timeouts, so make operations idempotent: creating a user who already exists returns a conflict with the existing id; deactivating an inactive user succeeds.
- **Store the IdP's `externalId`** and your own `id` separately, and never let SCIM change which tenant a user belongs to.
- **Rotate SCIM tokens** like any secret, and log every SCIM call.

## Audit logs as a product feature

Your internal logs are for you. A customer-visible **audit log** is for *them*: their security team uses it to investigate, their auditors to check controls. That changes the requirements.

**What to record**, for every security-relevant action: who (actor id and type: user, API key, SCIM, your support staff), on whose behalf, which tenant, what action (`role.grant`, `export.create`, `user.deactivate`, `sso.config.update`), on which target, when, from where (IP, user agent), the result (success or denied), and a request id that links to your traces. Logins, failed logins, permission changes, data exports, API key creation, SSO and SCIM configuration changes, and **your own staff's access** to the tenant's data all belong in it. Never record secrets, tokens or full request bodies.

**Tamper evidence.** An audit log that an attacker, or an insider, can quietly edit isn't evidence. Two layers:

1. **Append-only access**: the application's database role may `INSERT` and `SELECT`, never `UPDATE` or `DELETE`. With `GRANT SELECT, INSERT ON audit_events TO audit_writer`, both `UPDATE` and `DELETE` fail with `permission denied for table audit_events`.
2. **A hash chain**: each event stores the hash of the previous event of the same tenant, plus its own hash over its contents and that previous hash. Changing any event breaks every hash after it.

```java
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.sql.*;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.HexFormat;

public class AuditLog {
    static final String GENESIS = "0".repeat(64);

    // append one event, chained to the previous event of the same tenant
    static void append(Connection db, String tenant, String actor, String action, String target) throws Exception {
        db.setAutoCommit(false);
        try (var lock = db.prepareStatement("SELECT pg_advisory_xact_lock(hashtext(?))")) {
            lock.setString(1, tenant);                    // one writer per tenant chain at a time
            lock.execute();
        }
        String prev = GENESIS;
        try (var st = db.prepareStatement(
                "SELECT hash FROM audit_events WHERE tenant = ? ORDER BY seq DESC LIMIT 1")) {
            st.setString(1, tenant);
            try (ResultSet rs = st.executeQuery()) { if (rs.next()) prev = rs.getString(1); }
        }
        Instant at = Instant.now().truncatedTo(ChronoUnit.MICROS);   // what Postgres stores
        String hash = hash(prev, tenant, actor, action, target, at);
        try (var st = db.prepareStatement("""
                INSERT INTO audit_events (tenant, actor, action, target, at, prev_hash, hash)
                VALUES (?, ?, ?, ?, ?, ?, ?)""")) {
            st.setString(1, tenant);
            st.setString(2, actor);
            st.setString(3, action);
            st.setString(4, target);
            st.setTimestamp(5, Timestamp.from(at));
            st.setString(6, prev);
            st.setString(7, hash);
            st.executeUpdate();
        }
        db.commit();
        db.setAutoCommit(true);
    }

    // recompute the chain; report the first event that doesn't match
    static String verify(Connection db, String tenant) throws Exception {
        String prev = GENESIS;
        int n = 0;
        try (var st = db.prepareStatement(
                "SELECT seq, actor, action, target, at, prev_hash, hash FROM audit_events WHERE tenant = ? ORDER BY seq")) {
            st.setString(1, tenant);
            try (ResultSet rs = st.executeQuery()) {
                while (rs.next()) {
                    n++;
                    String expected = hash(prev, tenant, rs.getString(2), rs.getString(3), rs.getString(4),
                            rs.getTimestamp(5).toInstant());
                    if (!rs.getString(6).equals(prev) || !rs.getString(7).equals(expected)) {
                        return "BROKEN at seq " + rs.getLong(1) + " (event " + n + ")";
                    }
                    prev = rs.getString(7);
                }
            }
        }
        return "OK, " + n + " events, head " + prev.substring(0, 16) + "...";
    }

    static String hash(String prev, String tenant, String actor, String action, String target, Instant at)
            throws Exception {
        // an unambiguous encoding: length-prefixed fields, so "ab"+"c" differs from "a"+"bc"
        var sb = new StringBuilder(prev);
        for (String f : new String[]{tenant, actor, action, target, at.toString()}) {
            sb.append('|').append(f.length()).append(':').append(f);
        }
        byte[] d = MessageDigest.getInstance("SHA-256").digest(sb.toString().getBytes(StandardCharsets.UTF_8));
        return HexFormat.of().formatHex(d);
    }

    public static void main(String[] args) throws Exception {
        String url = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5432/security");
        try (Connection db = DriverManager.getConnection(url, "postgres", System.getenv("PGPASSWORD"))) {
            try (Statement st = db.createStatement()) {
                st.execute("DROP TABLE IF EXISTS audit_events");
                st.execute("""
                        CREATE TABLE audit_events (
                            seq       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                            tenant    text NOT NULL,
                            actor     text NOT NULL,
                            action    text NOT NULL,
                            target    text NOT NULL,
                            at        timestamptz NOT NULL,
                            prev_hash text NOT NULL,
                            hash      text NOT NULL)""");
            }
            append(db, "acme", "alice@acme.test", "user.login", "session:7f3a");
            append(db, "acme", "alice@acme.test", "role.grant", "user:bob@acme.test role:admin");
            append(db, "acme", "bob@acme.test", "export.create", "export:9001");
            append(db, "acme", "scim:okta", "user.deactivate", "user:carol@acme.test");
            System.out.println("before: " + verify(db, "acme"));

            try (Statement st = db.createStatement()) {   // an insider rewrites history
                st.executeUpdate("UPDATE audit_events SET actor = 'alice@acme.test' WHERE action = 'export.create'");
            }
            System.out.println("after:  " + verify(db, "acme"));
        }
    }
}
```

It uses the `security` database from [authentication and authorization](info:authn-authz). Run it with `java -cp 'lib/*' AuditLog.java`:

```
before: OK, 4 events, head fbeb5a03f244746c...
after:  BROKEN at seq 3 (event 3)
```

The head hash differs on every run, because each event's time is part of what's hashed. The "insider" changed who created the export, and verification pinpoints the first event that no longer matches. Three details in the code matter. The hash input is **length-prefixed**, so fields can't be shifted from one to the next without changing the hash. The timestamp is truncated to **microseconds**, because that's what Postgres stores; hash a nanosecond `Instant` and verification fails on platforms whose clock has nanoseconds. And appends for one tenant are serialized with an **advisory lock**, or two concurrent appends would both chain to the same predecessor.

A hash chain alone has a limit: someone who can write to the table can also *recompute* every later hash. So **anchor** it: periodically publish the current head hash somewhere the database's writers can't change, such as write-once object storage, a separate system, or the customer's own export. An edit then contradicts the anchor.

**Retention and export.** Keep events for a defined period, often tied to the customer's plan and their compliance needs (a year is a common ask), then delete them on schedule, which is also a privacy requirement. Offer export: a paginated API with stable ordering by `seq`, and ideally streaming to the customer's own log system (SIEM). Reading the audit log is itself an auditable action.

## Summary

- Enterprise customers expect SSO, SCIM and an audit log; each is also a security control.
- Support OIDC for new integrations and SAML because customers ask. Validate SAML assertions completely (signature over what you read, issuer, audience, destination, time, `InResponseTo`, replay) with a maintained library, never by hand.
- Configure SSO per tenant, route by verified domains only, key users by tenant and IdP subject, and enforce SSO when the tenant asks.
- SCIM lets the customer's IdP create, update and deactivate users. Deactivation must end every session, token and API key at once, scoped to the token's tenant.
- Customer audit logs record actor, tenant, action, target, time, source and result, never secrets. Make them append-only, hash-chained and anchored, with defined retention and an export.
