# Supply chain security

A typical Java service pulls in a hundred or more transitive dependencies from Maven Central, and each one runs with the service's full permissions. Package ecosystems have seen every kind of incident: a tiny package deleted and builds breaking across the internet, a popular package shipping a malicious update, a typo-squatted name stealing environment variables at install time. Add the base image, the build plugins, and the CI pipeline, and you have the **software supply chain**: all the code you run but didn't write.

## Where attacks come in

- **Vulnerable dependencies**: a library has a known flaw. By far the most common case.
- **Malicious packages**: typosquatting (a name one letter off), **dependency confusion** (a public package with the name of your private one), a hijacked maintainer account.
- **Compromised build systems**: a malicious CI action or build plugin runs with your pipeline's secrets.
- **Compromised base images and registries.**
- **Tampered artifacts**: what you deploy isn't what you built.

## How many jars are you running?

Here's a small service's `pom.xml` with six dependencies, the libraries this tutorial uses: the PostgreSQL driver, HikariCP, Jedis, Jackson, Micrometer and SLF4J:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 https://maven.apache.org/xsd/maven-4.0.0.xsd">
    <modelVersion>4.0.0</modelVersion>
    <groupId>example</groupId>
    <artifactId>jobs-service</artifactId>
    <version>1.0.0</version>

    <properties>
        <maven.compiler.release>25</maven.compiler.release>
        <project.build.sourceEncoding>UTF-8</project.build.sourceEncoding>
    </properties>

    <dependencies>
        <dependency>
            <groupId>org.postgresql</groupId>
            <artifactId>postgresql</artifactId>
            <version>42.7.15</version>
        </dependency>
        <dependency>
            <groupId>com.zaxxer</groupId>
            <artifactId>HikariCP</artifactId>
            <version>7.1.0</version>
        </dependency>
        <dependency>
            <groupId>redis.clients</groupId>
            <artifactId>jedis</artifactId>
            <version>8.1.0</version>
        </dependency>
        <dependency>
            <groupId>com.fasterxml.jackson.core</groupId>
            <artifactId>jackson-databind</artifactId>
            <version>2.23.1</version>
        </dependency>
        <dependency>
            <groupId>io.micrometer</groupId>
            <artifactId>micrometer-core</artifactId>
            <version>1.18.1</version>
        </dependency>
        <dependency>
            <groupId>org.slf4j</groupId>
            <artifactId>slf4j-simple</artifactId>
            <version>2.0.17</version>
        </dependency>
    </dependencies>
</project>
```

Save it in an empty directory and ask Maven what it actually resolves. `-DoutputFile` also writes the tree to a file, which the scanner below reads:

```bash
mvn dependency:tree -DoutputFile=tree.txt
```

```
example:jobs-service:jar:1.0.0
+- org.postgresql:postgresql:jar:42.7.15:compile
|  \- org.checkerframework:checker-qual:jar:3.55.1:runtime
+- com.zaxxer:HikariCP:jar:7.1.0:compile
|  \- org.slf4j:slf4j-api:jar:2.0.17:compile
+- redis.clients:jedis:jar:8.1.0:compile
|  +- org.apache.commons:commons-pool2:jar:2.13.1:compile
|  +- org.json:json:jar:20260814:compile
|  +- com.google.code.gson:gson:jar:2.15.0:compile
|  |  \- com.google.errorprone:error_prone_annotations:jar:2.50.0:compile
|  \- redis.clients.authentication:redis-authx-core:jar:0.2.0:compile
+- com.fasterxml.jackson.core:jackson-databind:jar:2.23.1:compile
|  +- com.fasterxml.jackson.core:jackson-annotations:jar:2.23:compile
|  \- com.fasterxml.jackson.core:jackson-core:jar:2.23.1:compile
+- io.micrometer:micrometer-core:jar:1.18.1:compile
|  +- org.jspecify:jspecify:jar:1.0.1:compile
|  +- io.micrometer:micrometer-commons:jar:1.18.1:compile
|  +- io.micrometer:micrometer-observation:jar:1.18.1:compile
|  \- org.hdrhistogram:HdrHistogram:jar:2.2.2:runtime
\- org.slf4j:slf4j-simple:jar:2.0.17:compile
```

Six declared, nineteen in total. Thirteen arrived without anyone choosing them; Jedis alone brought five. `mvn dependency:tree` is the first command to run on any Java codebase you inherit, the way you'd look at `node_modules`. (See [Maven](https://balaji1202.github.io/java.info/maven.html) for how resolution and scopes work.)

## A scanner in fifty lines

Production scanners for Java include OWASP Dependency-Check, Trivy, Grype, Snyk, and Dependabot or Renovate on the repository. To see what they do, write one. The **OSV** database (`osv.dev`) is a public, free vulnerability database covering Maven and most other ecosystems, with a simple query API: send a package name and version, get back the advisories that affect it.

```java
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Pattern;

public class OsvScan {
    // matches "group:artifact:jar:version:scope" in `mvn dependency:tree` output
    static final Pattern COORD = Pattern.compile("([\\w.\\-]+):([\\w.\\-]+):jar:([\\w.\\-]+):\\w+");
    static final ObjectMapper JSON = new ObjectMapper();
    static final HttpClient HTTP = HttpClient.newHttpClient();

    public static void main(String[] args) throws Exception {
        int scanned = 0, vulnerable = 0;
        for (String line : Files.readAllLines(Path.of(args[0]))) {
            var m = COORD.matcher(line);
            if (!m.find()) continue;
            String name = m.group(1) + ":" + m.group(2), version = m.group(3);
            scanned++;
            List<String> ids = advisories(name, version);
            if (!ids.isEmpty()) {
                vulnerable++;
                System.out.printf("VULN %-45s %-10s %d advisories, e.g. %s%n",
                        name, version, ids.size(), ids.subList(0, Math.min(3, ids.size())));
            }
        }
        System.out.println(scanned + " artifacts scanned, " + vulnerable + " with known advisories");
    }

    static List<String> advisories(String name, String version) throws Exception {
        String body = JSON.writeValueAsString(java.util.Map.of(
                "version", version, "package", java.util.Map.of("name", name, "ecosystem", "Maven")));
        var req = HttpRequest.newBuilder(URI.create("https://api.osv.dev/v1/query"))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(body)).build();
        JsonNode vulns = JSON.readTree(HTTP.send(req, HttpResponse.BodyHandlers.ofString()).body()).path("vulns");
        var ids = new ArrayList<String>();
        for (JsonNode v : vulns) {
            String id = v.path("id").asText();
            for (JsonNode alias : v.path("aliases")) {
                if (alias.asText().startsWith("CVE-")) id = alias.asText();
            }
            ids.add(id);
        }
        return ids;
    }
}
```

Run it on a deliberately old project. Save this tree as `old-tree.txt`:

```text
example:legacy-service:jar:1.0.0
+- org.apache.logging.log4j:log4j-core:jar:2.14.1:compile
|  \- org.apache.logging.log4j:log4j-api:jar:2.14.1:compile
+- com.fasterxml.jackson.core:jackson-databind:jar:2.9.8:compile
|  \- com.fasterxml.jackson.core:jackson-core:jar:2.9.8:compile
\- org.yaml:snakeyaml:jar:1.26:compile
```

```bash
java -cp 'lib/*' OsvScan.java old-tree.txt
```

```
VULN org.apache.logging.log4j:log4j-core           2.14.1     8 advisories, e.g. [CVE-2026-34480, CVE-2026-34477, CVE-2021-45046]
VULN org.apache.logging.log4j:log4j-api            2.14.1     1 advisories, e.g. [CVE-2026-49844]
VULN com.fasterxml.jackson.core:jackson-databind   2.9.8      60 advisories, e.g. [CVE-2020-11619, CVE-2020-25649, CVE-2020-8840]
VULN com.fasterxml.jackson.core:jackson-core       2.9.8      4 advisories, e.g. [CVE-2026-89425, CVE-2025-52999, CVE-2026-68494]
VULN org.yaml:snakeyaml                            1.26       7 advisories, e.g. [CVE-2022-25857, CVE-2022-38751, CVE-2022-38752]
5 artifacts scanned, 5 with known advisories
```

log4j-core 2.14.1's eight advisories include CVE-2021-44228, **Log4Shell**. Notice the transitive problem in one screen: `log4j-api` and `jackson-core` were never declared, and they're flagged anyway. Then the current project, from the `tree.txt` Maven wrote:

```bash
java -cp 'lib/*' OsvScan.java tree.txt
```

```
19 artifacts scanned, 0 with known advisories
```

Clean, today. These numbers are what OSV said when this was written (December 2026); advisories are added every week, so the same versions will look worse later. That's why scanning is a recurring job in CI, not a one-time event.

The limits of this scanner are the limits of most: it sees only what `mvn dependency:tree` lists, not the JDK or the container base image; it matches versions, not code. Go's `govulncheck` goes further and reports only vulnerabilities in functions your code actually calls; most Java scanners can't, so triage is partly manual.

## Triage: what to do with a finding

1. **Judge exploitability and exposure**, not just the severity score. Does untrusted input reach the vulnerable code? Is the service internet-facing?
2. **Upgrade** when a fixed version exists, and rely on tests and canaries to catch breakage.
3. **Mitigate** when you can't yet: disable the feature, restrict input, add a WAF rule.
4. **Accept, in writing, with an expiry date**, when it's not exploitable in your context.
5. **Measure time to remediate**: "critical findings fixed within N days" is a useful number to track.

```warn header="Read the advisory before picking a version"
A scanner's "fixed in" hint can point at the wrong line. For snakeyaml, the fix for its best-known deserialization flaw (CVE-2022-1471) is in 2.0, a new major version with a changed default; a "newest 1.x" hint would leave you exposed. Read the advisory, find the affected class or feature, and search your code for it.
```

## Reducing the risk

**Pin and verify.** Use exact versions; never version ranges (`[1.0,)`) or `LATEST`/`RELEASE`. Manage transitive versions in `<dependencyManagement>` or a BOM so one version is used everywhere. The Maven Enforcer plugin's `dependencyConvergence` and `requireUpperBoundDeps` rules fail the build when versions conflict. Maven verifies artifact checksums; run with `--strict-checksums` so a mismatch fails the build instead of warning. Gradle has dependency locking and dependency verification for the same purpose.

**Prevent dependency confusion.** Maven Central requires proof that you control a `groupId` (normally a domain you own), which already makes the npm-style attack harder. The remaining risk is a build that lists several repositories without clear rules. Send **all** resolution through your company's repository manager with a mirror of `*`, so an internal artifact can never be resolved from a public repository by accident.

**Fewer dependencies.** The JDK has an HTTP client, an HTTP server, cryptography and concurrency utilities; this tutorial leans on them on purpose. Each library is code that runs with your service's privileges.

**Review updates.** Dependabot or Renovate open the pull requests; read changelogs and diffs for anything that gained new transitive dependencies, network calls or build plugins. **Build plugins run during your build** with your credentials; pin and review them like dependencies.

**Harden CI.** Pin third-party CI actions to a **commit SHA**, not a tag (a tag can be moved by whoever controls the action's repository); give the pipeline token minimal permissions; don't expose secrets to builds of pull requests from forks; use ephemeral runners. [Fast CI](info:fast-ci) shows the pipeline these rules apply to.

**Rebuild and scan images.** The JDK and the operating system in your base image have advisories too. Rebuild regularly, prefer minimal images, and scan the image as well as the jars ([container images](info:container-images)).

**Sign and verify artifacts.** Sign images in the pipeline (Sigstore's `cosign` is common), record build provenance (the SLSA framework describes levels of it), and let the cluster run only images your pipeline signed. Then "what we deploy is what we built" is checked by a machine, not assumed.

## An SBOM you can query

A **software bill of materials** lists every component in an artifact. Generate a CycloneDX SBOM with Maven:

```bash
mvn org.cyclonedx:cyclonedx-maven-plugin:2.9.1:makeAggregateBom -DoutputFormat=json
```

It writes `target/bom.json`: here CycloneDX 1.6, 19 components, each with a package URL such as `pkg:maven/org.postgresql/postgresql@42.7.15?type=jar` and file hashes. Store one SBOM per **released** artifact, next to the image. When the next Log4Shell is announced, "are we affected?" becomes a query over the SBOMs of what's deployed, not an afternoon of grepping repositories:

```bash
jq -r '.components[] | select(.group=="redis.clients" or .name=="json") | "\(.group):\(.name)@\(.version)"' target/bom.json
```

```
redis.clients:jedis@8.1.0
org.json:json@20260814
```

## When a critical vulnerability is announced

1. Query the SBOMs: which deployed services contain the affected artifact and version?
2. Check reachability and exposure for each.
3. Patch or mitigate, most exposed first.
4. Rebuild and redeploy through the pipeline; record what you did.

Doing all four within hours is the real security measure, and it comes from a delivery pipeline that makes rebuilding and redeploying routine ([build once, promote](info:build-once-promote)).

## Summary

- Most of the code you run arrived transitively. `mvn dependency:tree` shows it; six direct dependencies became nineteen artifacts.
- Scanners match your exact versions against advisory databases such as OSV. Scan in CI on every build; results age weekly.
- Triage by exploitability and exposure; upgrade, mitigate, or accept with an expiry date. Read the advisory before choosing a version.
- Pin exact versions, converge transitive versions, fail on checksum mismatches, route all resolution through one repository manager, and pin CI actions to SHAs.
- Keep an SBOM per released artifact so "are we affected?" is a query. Sign artifacts so you deploy what you built.
