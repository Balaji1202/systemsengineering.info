# Secrets management

A service runs on secrets: database passwords, API keys, token signing keys, TLS private keys. One committed `.env` file or one key printed in a CI log can hand all of them to anyone who looks. Secrets must be **kept out of code, images and logs, handed to the workload at runtime, and rotatable without drama**.

## A secret you deleted is still there

The story happens in every company: a developer commits cloud credentials, notices, and removes them in the next commit. Problem solved? Let's check. A repository whose first commit contains a (fake) AWS key pair, and whose second commit replaces them with an environment lookup:

```bash
git init -q shop-config && cd shop-config
KEY_ID="AKIA2RX7QW4K""Z3PLM5TB"
KEY_SECRET="q8Jm2vT0xRw9LbN4cYp7""Hs3KdF6gZe1UaQi5WoEj"
cat > Config.java <<JAVA
public class Config {
    static final String AWS_ACCESS_KEY_ID = "$KEY_ID";
    static final String AWS_SECRET_ACCESS_KEY = "$KEY_SECRET";
}
JAVA
git add . && git commit -qm "add config"
cat > Config.java <<'JAVA'
public class Config {
    static final String AWS_ACCESS_KEY_ID = System.getenv("AWS_ACCESS_KEY_ID");
}
JAVA
git commit -qam "remove keys"
```

The keys are built from two pieces only so that this page doesn't trip secret scanners itself; the file the script writes contains them whole, just like a real mistake.

The working tree is clean; the history isn't. Scan both with **gitleaks**, a secret scanner, from its container image. `--redact` keeps the secret values out of the report, which matters once the report ends up in a CI log:

```bash
docker run --rm -v "$PWD":/repo ghcr.io/gitleaks/gitleaks:v8.30.0 git -v --redact --no-banner /repo
```

```
Finding:     static final String AWS_SECRET_ACCESS_KEY = "REDACTED"
Secret:      REDACTED
RuleID:      generic-api-key
File:        Config.java
Line:        3
Commit:      5240090208e0dc225ef8c8d486d32ee75581daa4
...

Finding:     ...WS_ACCESS_KEY_ID = "REDACTED";
Secret:      REDACTED
RuleID:      aws-access-token
File:        Config.java
Line:        2
Commit:      5240090208e0dc225ef8c8d486d32ee75581daa4
...

INF 2 commits scanned.
WRN leaks found: 2
```

Your commit hashes will differ.

Now scan only the current files with `dir` instead of `git`:

```bash
docker run --rm -v "$PWD":/repo ghcr.io/gitleaks/gitleaks:v8.30.0 dir --no-banner /repo
```

```
INF no leaks found
```

That difference is the whole lesson. Git history is permanent for everyone who cloned or forked the repository, and for the bots that scan public repositories within minutes of a push. **Deleting a secret in a later commit doesn't un-leak it.** The response is always:

1. **Rotate the secret immediately**: revoke it and issue a new one. Assume it's compromised.
2. **Check the provider's logs** for use of the leaked credential.
3. Optionally rewrite history to remove it, as hygiene, *after* rotating.

```smart header="Why the scan didn't use AWS's example key"
AWS documents an example key, `AKIAIOSFODNN7EXAMPLE`. Scanners deliberately ignore it, so a demo built on it finds nothing. The key above is random and fake.
```

## Where secrets should live

**A secrets manager**: AWS Secrets Manager, Google Secret Manager, Azure Key Vault, or HashiCorp Vault (and its open-source fork OpenBao). It encrypts secrets at rest, controls access by identity, **audits every read**, keeps versions, supports rotation, and some can issue **dynamic credentials**: Vault can create a database user that exists for one hour, for one service instance.

**Delivered at runtime, by identity.** The service authenticates with its own workload identity (a cloud role, a Kubernetes service account) and fetches its secret, or the platform mounts it as a file. In Kubernetes, a Secret is only base64-encoded, so restrict who can read Secrets, encrypt them at rest in the cluster, and prefer syncing from an external manager; [Kubernetes configuration and secrets](info:k8s-config-secrets) goes further.

**Never** in source code, Dockerfiles or image layers (`ENV` and build arguments are visible in the image, see [container images](info:container-images)), CI logs, tickets, chat, the frontend, or a shared spreadsheet.

On the application side, read secrets at startup from a mounted file or the environment, and fail with the secret's *name*, never its value:

```java
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.regex.Pattern;

public class Secrets {
    // a secret is read at runtime: from a mounted file if one is configured, else from the environment
    static String secret(String name) throws IOException {
        String file = System.getenv(name + "_FILE");               // e.g. DB_PASSWORD_FILE=/run/secrets/db_password
        if (file != null) return Files.readString(Path.of(file)).strip();
        String value = System.getenv(name);
        if (value == null) throw new IllegalStateException(name + " is not set");   // the name, never a value
        return value;
    }

    // a last line of defense for log output: mask anything that looks like a credential
    static final Pattern SENSITIVE = Pattern.compile(
            "(?i)(password|secret|token|authorization)([\"'=:\\s]+)(bearer\\s+)?[^\\s\"'&,;]+");

    static String redact(String line) {
        return SENSITIVE.matcher(line).replaceAll("$1$2$3***");
    }

    public static void main(String[] args) throws Exception {
        String password = secret("DB_PASSWORD");
        System.out.println("loaded DB_PASSWORD (" + password.length() + " chars)");
        System.out.println(redact("connecting to jdbc:postgresql://db/shop?user=api&password=hunter2"));
        System.out.println(redact("request headers: {Authorization: Bearer eyJhbGciOi.abc.def, Accept: */*}"));
        System.out.println(redact("{\"client_secret\": \"s3cr3t\", \"client_id\": \"report-job\"}"));
    }
}
```

Put a lab password in a file, the way a platform mounts a secret, and point the program at it:

```bash
echo 'a-long-lab-password-1' > db_password
DB_PASSWORD_FILE=$PWD/db_password java Secrets.java
```

```
loaded DB_PASSWORD (21 chars)
connecting to jdbc:postgresql://db/shop?user=api&password=***
request headers: {Authorization: Bearer ***, Accept: */*}
{"client_secret": "***", "client_id": "report-job"}
```

Files are preferable to environment variables where you can: environment variables are inherited by every child process, show up in crash reports and debug endpoints, and can't change while the process runs, while a mounted file can be updated in place for rotation.

The `redact` method is a **last line of defense**, not the main one. The main one is never passing secrets to a logger: don't log full request headers, connection strings with passwords, or raw request bodies.

## Rotation without downtime

Rotation should be a routine operation, not an emergency, and that only happens if it can't cause an outage. The pattern is **dual validity**:

1. Make the system accept both the old and the new secret for a while.
2. Roll the new secret out to every consumer.
3. Verify nothing uses the old one (provider logs, database connection stats).
4. Revoke the old one.

For a Postgres password, use two login roles that share one group role holding the grants. The API uses `blue` today; rotation brings `green` in, then retires `blue`:

```sql
-- once: jobs_api holds the grants; the login roles inherit them
CREATE ROLE jobs_api NOLOGIN;      -- skip if it exists from the IAM deep dive
CREATE ROLE jobs_api_blue  LOGIN PASSWORD '...' IN ROLE jobs_api;

-- rotation day
CREATE ROLE jobs_api_green LOGIN PASSWORD '...' IN ROLE jobs_api;
-- update the secret in the manager to green's credentials, roll the service, watch connections drain
ALTER ROLE jobs_api_blue NOLOGIN;
SELECT rolname, rolcanlogin FROM pg_roles WHERE rolname LIKE 'jobs_api_%' ORDER BY 1;
```

```
    rolname     | rolcanlogin 
----------------+-------------
 jobs_api_blue  | f
 jobs_api_green | t
(2 rows)
```

During the rollout both roles can log in, so old and new instances both work. Next time, rotate `blue` back in with a fresh password. (Passwords appear as `'...'` here; in practice the rotation job generates them and writes them straight to the secrets manager.)

For signing keys, publish the new public key in the JWKS **before** signing with the new private key, so every verifier already trusts it ([JWT validation](info:jwt-validation)). For certificates, see [mutual TLS](info:mtls).

## Preventing leaks

- **Scan before and after pushing**: gitleaks or trufflehog in a pre-commit hook and in CI, plus your platform's secret scanning. Scan the full history once when you adopt it.
- **Ignore `.env` files** in git and commit a `.env.example` with fake values.
- **Prefer short-lived credentials.** The best secret is one that expires before anyone can misuse it.
- **Least privilege per secret.** A leaked read-only key is a smaller incident than a leaked admin key.
- **Separate secrets per environment**, so a staging leak doesn't open production.
- **Canary tokens**: fake credentials planted where an attacker would look, which alert when used.
- **Developer machines** hold credentials too: cloud CLI sessions, SSH keys, `.env` files. Prefer SSO with short sessions, disk encryption, and never copy production secrets locally. A lost laptop is a potential credential leak.

## Summary

- A secret removed in a later commit is still in git history; scanners find it in seconds. Rotate first, then clean up.
- Keep secrets in a secrets manager and deliver them at runtime by workload identity; never in code, images, logs or chat.
- Read secrets from mounted files or the environment, fail with the name not the value, and keep them away from loggers.
- Rotate with dual validity: accept old and new, roll out, verify, revoke. Two database login roles sharing one group role make password rotation outage-free.
- Scan in pre-commit hooks and CI, prefer short-lived credentials, and keep one secret per service and environment.
