# Build once, promote everywhere

Suppose the pipeline builds the orders service once for staging, runs the tests there, and then builds it again for production. Between the two builds, a dependency published a new patch version, and the production build picked it up. The code that was tested is not the code that shipped.

The fix is the backbone of reliable backend delivery: **build an artifact once, and deploy that exact artifact to every environment**. [CI that stays fast and trusted](info:fast-ci) ended with an image tagged with the commit SHA. This article turns that image into something you can promote, trace and trust.

## Why rebuilding per environment is a bug

Imagine a pipeline that builds a fresh image for staging, runs tests there, then builds again for production. The two builds differ in ways nobody chose:

- The base image tag may now point to a newer build ([Container images](info:container-images): tags move).
- A dependency range like `[2.23,)` may resolve to a newer version.
- A build script may download a tool whose latest release changed.

You tested one thing and shipped another. When production breaks, "but it passed staging" proves nothing.

The fix is a pipeline shaped like this:

1. CI builds the image **once**, from one commit.
2. It pushes the image to a registry and records its **digest**.
3. Each environment deploys **that digest**: staging first, then production.
4. Everything that differs between environments comes from **configuration** supplied at run time, never from a different build.

![A commit is built once into an image in the registry; staging and production run the same digest with their own configuration](build-once-promote-flow.svg)

Moving an artifact from one environment to the next without changing it is called **promotion**.

## Configuration must live outside the image

Promotion only works if the image contains nothing environment-specific. Database hosts, credentials, feature switches and limits arrive when the container starts, as environment variables or mounted files. This is the "config" rule of the twelve-factor app methodology, and [Configuration and secrets in production](https://balaji1202.github.io/java.info/prod-config.html) shows how Spring Boot reads it.

There are two kinds of value, and the difference matters:

- **Identity**: which code this is. The commit SHA, the build time. It's the same everywhere, so it's fine, even desirable, to bake it into the image.
- **Configuration**: how this copy should behave here. It differs per environment, so it must not be in the image.

Here's a minimal service that keeps them apart. It reads its version from the image and its configuration from the environment, and refuses to start without required configuration. Save it as `src/OrdersApi.java` in a new project folder:

```java
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;

public class OrdersApi {
    public static void main(String[] args) throws Exception {
        // Identity: baked into the image at build time.
        String version = System.getenv().getOrDefault("APP_VERSION", "dev");
        // Configuration: supplied by each environment at run time.
        String environment = required("APP_ENV");
        String databaseHost = required("DB_HOST");

        var server = HttpServer.create(new InetSocketAddress(8080), 0);
        server.createContext("/version", exchange -> {
            byte[] body = """
                    {"service":"orders","version":"%s","env":"%s","db":"%s"}
                    """.formatted(version, environment, databaseHost).getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().add("Content-Type", "application/json");
            exchange.sendResponseHeaders(200, body.length);
            exchange.getResponseBody().write(body);
            exchange.close();
        });
        server.start();
        System.out.println("orders " + version + " started in " + environment);
    }

    static String required(String name) {
        String value = System.getenv(name);
        if (value == null || value.isBlank()) {
            System.err.println("missing required configuration: " + name);
            System.exit(1);
        }
        return value;
    }
}
```

The `Dockerfile`, in the project folder next to `src/`, receives the commit SHA as a build argument and records it twice: as an environment variable the code reads, and as a standard OCI label that tools can read without running the image:

```dockerfile
FROM eclipse-temurin:25-jdk AS build
WORKDIR /src
COPY src/ src/
RUN javac -d classes src/*.java

FROM eclipse-temurin:25-jre
ARG GIT_SHA=unknown
LABEL org.opencontainers.image.revision=$GIT_SHA \
      org.opencontainers.image.source=https://github.com/example/orders
ENV APP_VERSION=$GIT_SHA
RUN useradd --system --uid 10001 app
WORKDIR /app
COPY --from=build /src/classes/ classes/
USER 10001
ENTRYPOINT ["java", "-cp", "classes", "OrdersApi"]
```

Build it once, then run the same image as "staging" and as "production":

```bash
docker build --build-arg GIT_SHA=3f9a1c2 -t orders:3f9a1c2 .

docker run -d --rm --name orders-staging -p 8081:8080 \
  -e APP_ENV=staging -e DB_HOST=db.staging.internal orders:3f9a1c2
docker run -d --rm --name orders-prod -p 8082:8080 \
  -e APP_ENV=production -e DB_HOST=db.prod.internal orders:3f9a1c2

curl -s localhost:8081/version
curl -s localhost:8082/version
```

```
{"service":"orders","version":"3f9a1c2","env":"staging","db":"db.staging.internal"}
{"service":"orders","version":"3f9a1c2","env":"production","db":"db.prod.internal"}
```

Same version, different configuration. And both containers really run the same bytes (the long ID is the image's digest, so yours will differ):

```bash
docker inspect orders-staging orders-prod --format '{{.Name}} {{.Image}}'
```

```
/orders-staging sha256:8a622f2cce1c55dc3cf54455b78ba7d574d3f1748531523d89e9b0f9971e1a10
/orders-prod sha256:8a622f2cce1c55dc3cf54455b78ba7d574d3f1748531523d89e9b0f9971e1a10
```

Stop them with `docker stop orders-staging orders-prod` (`--rm` removes them). Without configuration, the service stops immediately with a clear message, instead of limping along with a default that points at the wrong database:

```bash
docker run --rm orders:3f9a1c2; echo "exit $?"
```

```
missing required configuration: APP_ENV
exit 1
```

```warn header="Defaults that hide mistakes"
A default like `DB_HOST=localhost` feels convenient, until production starts with a missing variable and quietly connects to nothing, or to the wrong thing. Give defaults to settings where any value is safe (a log level). Give none to settings that must be chosen on purpose (where the data lives, credentials).
```

## Make "what is running?" a one-step question

During an incident, the first question is often "what changed?", and the second is "what exactly is running right now?". Answer it before anyone asks:

- **Expose the version** on an endpoint (`/version` above, or Actuator's `info` endpoint in Spring Boot; see [Health checks with Actuator](https://balaji1202.github.io/java.info/actuator.html)).
- **Log it** in the startup line and add it as a label on metrics, so that a graph can be split by version and a latency step lines up with a release.
- **Label the image** with the commit, source repository and CI run URL (the `org.opencontainers.image.*` labels).
- **Keep a deployment history**: which digest went to which environment, when, and who approved it. Your deployment tool or orchestrator records much of this; make sure someone can find it at 3 a.m.

## What gets checked before promotion

The pipeline is also the place where an artifact earns trust. Typical gates, all automated:

- **Dependency vulnerability scanning**: known CVEs in your Maven dependencies.
- **Image scanning**: known CVEs in the base image's operating system packages and in the JRE.
- **Secret scanning** of the repository, to catch committed credentials.
- **A software bill of materials (SBOM)**: a machine-readable list of every component in the image. When the next big library vulnerability is announced, the SBOM tells you in minutes which deployed images contain it.
- **A signature or provenance attestation** that proves the image was built by your pipeline from a given commit. Production can then refuse images that weren't.

The last two are the subject of [Supply chain security](info:supply-chain).

```smart header="Today's tools"
For dependencies: OWASP Dependency-Check, or Dependabot alerts on GitHub. For images: Trivy and Grype, both open source. For secrets in the repository: gitleaks, or GitHub's built-in secret scanning. For signatures: Sigstore's `cosign`. For GitOps controllers (below): Argo CD and Flux. Your platform may bundle its own; the gates matter more than the brand.
```

Scanners always find something. Decide a **policy** up front, for example "block on critical or high vulnerabilities that have a fix available; report the rest", and write it down. A gate that fails on every warning gets bypassed within a week; a gate with a clear rule gets respected.

## Environments and the path to production

A common promotion flow:

1. Merge to `main`. CI builds, tests, scans and pushes `orders@sha256:...`.
2. The digest is **deployed automatically to staging**.
3. **Smoke tests** run against staging: a handful of checks that the service starts, answers `/version` with the expected SHA, reaches its database, and handles one real request end to end.
4. The **same digest** goes to production, automatically or after an approval, depending on the team's risk appetite.
5. Production gets the same smoke tests, and someone watches the dashboards for the first minutes ([Deployment strategies](info:deployment-strategies) makes that watching automatic).

Staging is only as useful as it is similar to production: the same configuration *shape* (same variables, same kinds of dependencies), realistic data volume, the same deployment method. A staging environment that's deployed differently tests a different thing.

Ship **small and often**. A release with one change that breaks has an obvious cause and an easy rollback. A release with forty changes has neither.

## GitOps in one paragraph

In **GitOps**, the desired state of each environment (which digest runs, how many replicas, which configuration) lives in a Git repository, and a controller running inside the environment keeps the environment matching the repository. Deploying is a pull request that changes a digest; rolling back is reverting that commit. You get review, an audit trail and a single source of truth for free. It relies on the control-loop idea at the heart of [Kubernetes](info:kubernetes): declare what you want, and let a controller make it so.

## Summary

- Build an artifact once, from one commit, and promote the same digest through every environment. Rebuilding per environment ships something you didn't test.
- Keep identity (the commit SHA) in the image and configuration (hosts, credentials, switches) outside it, supplied at run time.
- Fail fast on missing required configuration; give defaults only to settings where any value is safe.
- Make the running version visible: an endpoint, log lines, metric labels, image labels and a deployment history.
- Gate promotion with automated scans, an SBOM and signatures, under a written policy for what blocks.
- Deploy to staging automatically, smoke-test, then promote the same digest to production in small, frequent steps.
