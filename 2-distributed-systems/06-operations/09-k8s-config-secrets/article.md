deep: true

---

# Kubernetes configuration and secrets

This is a deep dive: it goes beyond the ConfigMap in [Kubernetes](info:kubernetes) into how configuration and secrets reach pods, how they change, and what actually protects them. You can skip it and continue with [Probes and zero-downtime rollouts](info:probes-rollouts).

Configuration can enter a service at two moments: when the image is built, or when the container starts. A database password baked into the image at build time is readable by anyone who can pull the image, so nothing secret may go there. [Build once, promote everywhere](info:build-once-promote) established the rule: the image is identical in every environment, and anything environment-specific or sensitive arrives at run time. [Configuration and secrets in production](https://balaji1202.github.io/java.info/prod-config.html) showed the application side in Spring Boot. This article covers the Kubernetes side.

## ConfigMaps and Secrets

Kubernetes has two objects for run-time settings:

- A **ConfigMap** holds non-sensitive configuration: log levels, feature switches, URLs, limits.
- A **Secret** holds sensitive values: passwords, tokens, private keys.

Both are key-value maps, and a pod can receive them in two ways: as **environment variables**, or as **files** in a mounted volume.

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: orders-config
data:
  log_level: INFO
  max_page_size: "100"
```

```yaml
spec:
  containers:
    - name: orders
      image: ghcr.io/example/orders:3f9a1c2
      env:
        - name: MAX_PAGE_SIZE
          valueFrom:
            configMapKeyRef: { name: orders-config, key: max_page_size }
        - name: DB_PASSWORD
          valueFrom:
            secretKeyRef: { name: orders-db, key: password }
      volumeMounts:
        - name: config
          mountPath: /etc/orders
          readOnly: true
  volumes:
    - name: config
      configMap:
        name: orders-config
```

With this, `MAX_PAGE_SIZE` and `DB_PASSWORD` are environment variables, and every key of the ConfigMap is also a file: `/etc/orders/log_level` contains `INFO`.

The two ways behave differently when the value changes:

- **Environment variables are fixed when the container starts.** Changing the ConfigMap or Secret does nothing to running pods.
- **Mounted files are updated in place**, usually within a minute or two, by the kubelet. A process that re-reads the file picks up the new value without a restart.

So prefer files for anything that may change while pods run: rotated passwords, certificates, log levels.

```warn header="subPath mounts never update"
Mounting a single key with `subPath` (to place one file into an existing directory) is common, and such files are **not** updated when the ConfigMap or Secret changes. If you rely on updates, mount the whole volume into its own directory.
```

## Reloading a mounted file

The kubelet doesn't edit the files in place. It writes a complete new copy of all keys into a fresh hidden directory, then atomically swaps a symlink, `..data`, to point at it. The visible files are symlinks through `..data`. This guarantees a reader sees either the old set of values or the new set, never a half-written mix.

A Java service can take advantage of this by re-reading the file periodically, validating the new value, and keeping the old one if the new one is bad:

```java
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalTime;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

public class ReloadingConfig {
    static final Path FILE = Path.of(System.getenv().getOrDefault("CONFIG_DIR", "/etc/orders"), "log_level");
    static final AtomicReference<String> logLevel = new AtomicReference<>();

    public static void main(String[] args) throws Exception {
        logLevel.set(read());                                  // fail at startup if it's missing
        log("started with log_level=" + logLevel.get());

        var scheduler = Executors.newSingleThreadScheduledExecutor();
        scheduler.scheduleWithFixedDelay(() -> {
            try {
                String current = read();
                String previous = logLevel.getAndSet(current);
                if (!current.equals(previous)) log("reloaded log_level: " + previous + " -> " + current);
            } catch (IOException | IllegalArgumentException e) {
                log("keeping log_level=" + logLevel.get() + ", new value rejected: " + e.getMessage());
            }
        }, 1, 1, TimeUnit.SECONDS);
        Thread.sleep(Long.parseLong(args.length > 0 ? args[0] : "60000"));
        scheduler.shutdownNow();
    }

    static String read() throws IOException {
        String value = Files.readString(FILE).strip();
        if (!value.matches("DEBUG|INFO|WARN|ERROR")) throw new IllegalArgumentException("invalid log_level '" + value + "'");
        return value;
    }

    static void log(String message) {
        System.out.println(LocalTime.now().withNano(0) + " " + message);
    }
}
```

You can test it without a cluster by mimicking the kubelet in a Linux container: publish each new value into a fresh directory, then swap the `..data` symlink with an atomic rename. Save `ReloadingConfig.java` and this script, `kubelet.sh`, in an empty folder:

```bash
publish() {
  new=/etc/orders/..$(date +%s%N); mkdir $new; printf "%s" "$1" > $new/log_level
  ln -s $(basename $new) /etc/orders/..data_tmp && mv -T /etc/orders/..data_tmp /etc/orders/..data
  ln -sf ..data/log_level /etc/orders/log_level
}
mkdir -p /etc/orders
publish INFO
java ReloadingConfig.java 7000 &     # run for seven seconds
sleep 3; publish DEBUG
sleep 2; publish VERBOSE             # not a valid level
wait
```

Run it in a throwaway container that shares the folder:

```bash
docker run --rm -v "$PWD":/lab -w /lab eclipse-temurin:25-jdk bash kubelet.sh
```

The program ran for seven seconds while the "kubelet" published `INFO`, then `DEBUG`, then an invalid `VERBOSE`:

```
04:48:29 started with log_level=INFO
04:48:32 reloaded log_level: INFO -> DEBUG
04:48:34 keeping log_level=DEBUG, new value rejected: invalid log_level 'VERBOSE'
04:48:35 keeping log_level=DEBUG, new value rejected: invalid log_level 'VERBOSE'
```

A bad value pushed to a running fleet didn't take it down: each pod kept its last good value and said so in its logs. Spring Boot users get similar behavior from Spring Cloud Kubernetes, but the principle (validate, then swap atomically, keep the old value on failure) is the same.

## Changing configuration safely

For settings read only at startup, a ConfigMap change has no effect until pods restart, and nothing restarts them by itself. Two common approaches:

- **Restart deliberately** after the change: `kubectl rollout restart deployment/orders` performs a rolling update with the same image.
- **Make the change part of the pod template**: put a hash of the configuration in a pod annotation (Helm and Kustomize can do this automatically). A config change changes the template, which triggers a normal rolling update, with readiness checks and an easy rollback. An even simpler variant is to give the ConfigMap a new name for each version (`orders-config-v7`) and point the Deployment at it.

The second approach treats configuration like code: reviewed, versioned, rolled out gradually, and reversible. A bad configuration pushed to all pods at once is as dangerous as a bad release; [Incident case studies](info:incident-case-studies) has a global outage caused by exactly that.

And from the application side, the rules from [Build once, promote everywhere](info:build-once-promote) still apply: validate configuration at startup and refuse to start with a clear message; give no defaults to settings that must be chosen deliberately; log the effective configuration at startup, with secrets redacted, so you can tell what a running pod actually uses.

## A Secret isn't secret by default

This surprises almost everyone. A Secret's values are stored **base64-encoded**, and base64 is an encoding, not encryption:

```bash
echo -n 'pg-orders-s3cret' | base64
echo cGctb3JkZXJzLXMzY3JldA== | base64 -d
```

```
cGctb3JkZXJzLXMzY3JldA==
pg-orders-s3cret
```

Anyone allowed to read the Secret object can decode it in one command:

```bash
kubectl get secret orders-db -o jsonpath='{.data.password}' | base64 -d
```

What actually protects a Secret is everything around it:

- **RBAC.** Kubernetes' role-based access control decides who can `get` Secrets. Few people and few service accounts should be able to; and anyone who can create pods in a namespace can mount any Secret in it, so that permission is effectively Secret access too.
- **Encryption at rest.** Secrets live in etcd. The API server can encrypt them before storing them, ideally with a key held in a cloud key management service. Managed Kubernetes offerings provide this, though not always turned on by default; check.
- **An external secrets manager.** Store the real secret in a cloud secrets manager or HashiCorp Vault, which add audit logs, fine-grained access and automatic rotation, and let a controller (the External Secrets Operator, or the Secrets Store CSI driver) copy it into the cluster or mount it into pods.
- **Never commit Secret manifests in plain form.** Base64 in a Git repository is a plaintext password in a Git repository. Use the external manager, or an encrypted format (Sealed Secrets, SOPS) that only the cluster can decrypt.

[Secrets management](info:secrets-management) goes deeper on all of these.

```warn header="Assume anything you've seen is leaked"
A secret that ever appeared in a repository, an image, a log, a CI output or a chat message should be treated as compromised and rotated. Deleting the commit doesn't help: clones, caches and forks keep it.
```

## Rotating a database password without downtime

Rotation is the real test of a configuration setup. The safe sequence relies on **overlap**: never remove the old credential before the new one is in use everywhere.

1. **Create a second credential** that the database accepts alongside the old one: a new user with the same grants, or (in databases that support it) a second password for the same user.
2. **Update the Secret** (or the external manager) with the new credential.
3. **Roll it out.** If the application reads the password from a mounted file and opens new connections with whatever the file says, new connections pick it up as the kubelet updates the file. If it reads an environment variable, do a rolling restart.
4. **Verify** that nothing uses the old credential any more: the database's connection logs or `pg_stat_activity` (in PostgreSQL) show which user each session logged in as.
5. **Revoke the old credential.**

It's the same shape as expand and contract in [Deployment strategies](info:deployment-strategies): add the new, move everyone over, verify, remove the old.

## Summary

- ConfigMaps hold configuration and Secrets hold credentials; pods receive them as environment variables or mounted files.
- Environment variables are fixed at container start. Mounted files update in place, through an atomic `..data` symlink swap, unless mounted with `subPath`.
- Re-read mounted files, validate new values, and keep the last good value on failure.
- Roll configuration changes out like code: a hash annotation or versioned ConfigMap names make a change trigger a normal rolling update.
- Secrets are only base64-encoded. Real protection comes from RBAC, encryption at rest, an external secrets manager, and never committing them in plain form.
- Rotate credentials with overlap: add the new one, roll it out, verify nothing uses the old one, then revoke it.
