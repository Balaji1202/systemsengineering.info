# Containers for the JVM

A production Dockerfile usually has two stages: one image with the full build toolchain compiles the app, and a second, small image runs the result. The compiler and build caches never ship.

A Java service uses this trick too, but the JVM brings its own wrinkles: it isn't a static binary, it **reads the container's memory limit** to size its heap, it only shuts down gracefully if the signal actually reaches it, and a stripped-down runtime can fail in surprising ways.

java.info covers the basics: [Docker for Java applications](https://balaji1202.github.io/java.info/docker.html) (images, layers, a first multi-stage Dockerfile) and [Docker Compose](https://balaji1202.github.io/java.info/compose.html). This article applies them to the scheduler from [the previous articles](info:workers-leases) and focuses on what goes wrong. What a container actually *is*, underneath, comes later in [Namespaces](info:namespaces) and [cgroups](info:cgroups).

## A multi-stage Dockerfile

The image is built from the scheduler project as it stands after [the workers](info:workers-leases):

```
scheduler/
├── Dockerfile
├── .dockerignore
├── compose.yaml
├── pom.xml
├── schema.sql
└── src/main/java/
    ├── Api.java
    ├── Db.java
    ├── Log.java
    └── Worker.java
```

[The ingestion API](info:ingestion-api) showed only the properties and dependencies of `pom.xml`. Maven needs the whole file, with the project's coordinates around them:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 https://maven.apache.org/xsd/maven-4.0.0.xsd">
    <modelVersion>4.0.0</modelVersion>

    <groupId>info.systemsengineering</groupId>
    <artifactId>scheduler</artifactId>
    <version>1.0</version>
    <packaging>jar</packaging>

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
            <groupId>com.fasterxml.jackson.core</groupId>
            <artifactId>jackson-databind</artifactId>
            <version>2.23.1</version>
        </dependency>
        <dependency>
            <groupId>org.slf4j</groupId>
            <artifactId>slf4j-simple</artifactId>
            <version>2.0.17</version>
        </dependency>
    </dependencies>
</project>
```

`<packaging>jar</packaging>` makes `mvn package` compile `src/main/java` into `target/classes`. The Dockerfile copies those classes and the dependency jars, not the jar itself:

```dockerfile
# ---- stage 1: build with Maven and the full JDK
FROM maven:3.9-eclipse-temurin-25 AS build
WORKDIR /src
COPY pom.xml .
RUN mvn -B -q dependency:go-offline
COPY src ./src
RUN mvn -B -q package && mvn -B -q dependency:copy-dependencies -DoutputDirectory=target/lib

# ---- stage 2: run on a JRE, as a non-root user
FROM eclipse-temurin:25-jre
RUN useradd --system --uid 10001 app
WORKDIR /app
COPY --from=build /src/target/lib ./lib
COPY --from=build /src/target/classes ./classes
USER 10001
ENV JAVA_TOOL_OPTIONS="-XX:MaxRAMPercentage=75 -XX:+ExitOnOutOfMemoryError"
EXPOSE 8080
ENTRYPOINT ["java", "-cp", "classes:lib/*", "Api"]
```

And a `.dockerignore`, so the build context doesn't drag in `target/`, `.git` or logs:

```
target/
.git/
*.md
*.log
```

What each choice buys:

- **`pom.xml` is copied and resolved before the source.** Docker caches each layer and rebuilds from the first one that changed. Dependencies change rarely, so after a code change the slow download layer is reused.
- **A JRE in the final stage.** No compiler, no Maven, no source code in production.
- **A non-root user.** A compromised process has fewer powers.
- **`-XX:+ExitOnOutOfMemoryError`.** After an `OutOfMemoryError` the JVM's state is unreliable. Exiting lets the platform start a clean instance instead of keeping a half-dead one.
- **The exec form of `ENTRYPOINT`** (a JSON array). This one deserves its own section.

Build it:

```bash
docker build -t scheduler:1.0 .
```

The same image runs both programs: the API by default, the worker by overriding the entrypoint with `Worker` as the main class.

## Who receives SIGTERM

`docker stop`, Compose and Kubernetes all stop a container the same way: `SIGTERM` to **process 1** in the container, then `SIGKILL` after a grace period (10 seconds for `docker stop`).

With the exec form, `ENTRYPOINT ["java", ...]`, the JVM *is* process 1. It receives `SIGTERM`, runs the shutdown hook from [The ingestion API](info:ingestion-api), and drains. We checked: `docker compose stop api` returned in about a second, the log showed `shutdown: draining` then `api stopped cleanly`, and the exit code was 143 (128 + `SIGTERM`).

With the **shell form**, `ENTRYPOINT java -cp ... Api`, Docker wraps the command in `sh -c`. Now the shell is process 1, and it doesn't pass `SIGTERM` on to the JVM. We ran the same image that way and stopped it:

```
process 1 in the container : sh -c java -cp "classes:lib/*" Api
docker stop took           : 10.05 s
"shutdown: draining" logged: no
exit code                  : 137   (128 + SIGKILL)
```

Docker waited out the full grace period, then killed the JVM. In-flight requests were dropped and the pool was never closed. It's one of the most common reasons a Java container "ignores" graceful shutdown.

```warn header="Wrapper scripts need exec"
If you do need a shell script as the entrypoint (to compute flags, say), end it with `exec java ...`. `exec` replaces the shell with the JVM, so the JVM becomes process 1 and gets the signal.
```

## The JVM and the memory limit

Old JVMs sized their heap from the **host's** RAM, ignored the container limit, grew past it, and were killed by the kernel (exit code 137, `OOMKilled`). Modern JVMs read the container's cgroup limit. By default the maximum heap is **25%** of the memory the JVM sees. We ran the plain `eclipse-temurin:25-jre` image with a 512 MB limit:

```bash
docker run --rm --memory=512m eclipse-temurin:25-jre \
    java -XX:+PrintFlagsFinal -version | grep -E ' MaxHeapSize '
```

```
default                    : MaxHeapSize = 134217728   (128 MB, 25% of 512 MB)
-XX:MaxRAMPercentage=75    : MaxHeapSize = 402653184   (384 MB, 75% of 512 MB)
```

25% is conservative for a container that runs only one JVM, which is why our Dockerfile raises it. But not to 100%: a JVM needs memory **outside** the heap too. Thread stacks, metaspace (class metadata), the JIT's code cache, direct buffers and the garbage collector's own structures all sit on top of the heap. With `-Xmx512m` in a 512 MB container, the heap alone can reach the limit, and the kernel kills the process. Start somewhere between 60% and 75%, then measure under load. java.info's [JVM memory](https://balaji1202.github.io/java.info/memory.html) article explains the regions.

The same goes for CPU: the JVM sizes its garbage collector threads, its default `ForkJoinPool` (which also schedules virtual threads) and more from the CPU count it sees, and a container limit changes that count. Set the CPU limit deliberately, not by accident.

## Smaller: a custom runtime with jlink

The JRE contains modules the scheduler never uses: Swing, XML processing, scripting and more. `jdeps` lists the modules the code actually needs, and `jlink` builds a runtime containing only those:

```dockerfile
# ---- stage 2: a runtime with only the modules the app uses
FROM eclipse-temurin:25-jdk AS runtime
COPY --from=build /src/target /app
RUN MODULES=$(jdeps --ignore-missing-deps --multi-release 25 --print-module-deps \
        --class-path "$(echo /app/lib/*.jar | tr ' ' ':')" /app/classes) \
 && echo "modules: $MODULES" \
 && jlink --add-modules "$MODULES" --strip-debug --no-header-files --no-man-pages \
        --compress=zip-6 --output /opt/rt

# ---- stage 3: a small OS image, the runtime and the app
FROM debian:trixie-slim
RUN useradd --system --uid 10001 app
COPY --from=runtime /opt/rt /opt/rt
COPY --from=build /src/target/lib /app/lib
COPY --from=build /src/target/classes /app/classes
WORKDIR /app
USER 10001
ENV JAVA_TOOL_OPTIONS="-XX:MaxRAMPercentage=75 -XX:+ExitOnOutOfMemoryError"
ENTRYPOINT ["/opt/rt/bin/java", "-cp", "classes:lib/*", "Api"]
```

The first stage is unchanged. What we measured:

```
modules: java.base,java.desktop,java.management,java.naming,java.sql,jdk.httpserver

runtime directory        JRE image: 191 MB    jlink runtime: 61 MB
whole image (du of /)    JRE image: 362 MB    jlink image:  169 MB
```

(`docker images` on Docker Desktop reported 500 MB and 251 MB, because it counts the compressed layers too; compare like with like.) `java.desktop` looks odd for a server, but the PostgreSQL driver refers to classes in it. Also notice what's *missing*: running `jdeps` on the driver's jar alone also lists `java.security.jgss`, which the driver uses only for Kerberos logins. The whole-classpath run, with `--ignore-missing-deps`, dropped it. We log in with a password, so we don't need it, but a team that uses Kerberos would find out at runtime.

```warn header="jdeps can't see everything"
`jdeps` reads class files for direct references. Code loaded by name at runtime, through `ServiceLoader` or reflection, is invisible to it: security providers, extra charsets, locale data, the JFR and diagnostic tools (`jcmd` isn't in this runtime at all). A classic example: before Java 22, elliptic-curve cryptography lived in its own module, `jdk.crypto.ec`, which `jdeps` didn't list, so a jlinked app's first TLS connection failed with a handshake error. Since Java 22 that code is part of `java.base`; we checked that our 61 MB runtime connects to a Postgres server that requires TLS 1.3. The lesson stays: **test a minimized runtime by running the real application against its real dependencies**, with TLS, time zones and locales if you use them. If that sounds fragile, the plain JRE image is a fine choice.
```

## The whole system with Compose

`compose.yaml` starts Postgres, the API, and two workers:

```yaml
services:
  postgres:
    image: postgres:18
    environment:
      POSTGRES_DB: scheduler
      POSTGRES_PASSWORD: ${PGPASSWORD:?set PGPASSWORD}
    volumes:
      - pgdata:/var/lib/postgresql
      - ./schema.sql:/docker-entrypoint-initdb.d/schema.sql:ro
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres -d scheduler"]
      interval: 2s
      retries: 15

  api:
    build: .
    image: scheduler:1.0
    environment:
      DATABASE_URL: jdbc:postgresql://postgres:5432/scheduler
      PGPASSWORD: ${PGPASSWORD}
    ports:
      - "8080:8080"
    depends_on:
      postgres:
        condition: service_healthy

  worker:
    image: scheduler:1.0
    entrypoint: ["java", "-cp", "classes:lib/*", "Worker"]
    environment:
      DATABASE_URL: jdbc:postgresql://postgres:5432/scheduler
      PGPASSWORD: ${PGPASSWORD}
      SLOTS: "4"
      LEASE_SECONDS: "5"
    deploy:
      replicas: 2
    depends_on:
      postgres:
        condition: service_healthy
      api:
        condition: service_started

volumes:
  pgdata:
```

Points worth noticing:

- **`condition: service_healthy`** waits until Postgres accepts connections, not just until its container starts. Without it, the JVMs can start first and fail to build their pools.
- Containers reach the database at **`postgres:5432`**, the service name. Inside a container, `localhost` is the container itself.
- `schema.sql` in `docker-entrypoint-initdb.d` runs once, when the volume is empty.
- The password comes from your shell's environment (`PGPASSWORD` from your `.env`), not from the file. In production it would come from a secrets manager ([Secrets management](info:secrets-management)).
- Port 8080 must be free, so stop the API you started by hand first.

Bring it up and check the workers:

```bash
docker compose up -d --build --wait
docker compose logs worker | grep "worker started"
```

```
worker-2  | {"ts":"...","level":"INFO","msg":"worker started","worker":"worker-3e7c22e4","slots":4,"lease_s":5.0}
worker-1  | {"ts":"...","level":"INFO","msg":"worker started","worker":"worker-94ec6f31","slots":4,"lease_s":5.0}
```

```warn header="Every container's process id is 1"
Our first version of `Worker` named itself `"worker-" + pid`. On a laptop that's unique. In Compose, both workers logged `"worker":"worker-1"`, because each JVM is process 1 in its own container. The fence on `attempts` still kept results correct, but `lease_owner` no longer said who held a job, the `runs` table credited all 12 executions to `worker-1`, and the logs couldn't tell the workers apart. That's why `Worker` now uses a random suffix. Anything that relied on a process id or a hostname being unique deserves a second look in containers.
```

Now the crash story, end to end: we submitted 8 jobs of 6 seconds each, waited 1.5 seconds, and ran `docker kill` on one worker container. All 8 jobs succeeded 11 seconds after the kill. 4 needed a second attempt, and `runs` held 12 rows: the dead worker's leases expired and the surviving worker took its jobs over.

Then `docker compose stop`: the API logged `shutdown: draining` and `api stopped cleanly`, and the surviving worker logged `worker draining` and `worker stopped cleanly`. `SIGTERM` reached every JVM.

Clean up with `docker compose down -v` (`-v` also deletes the database volume).

## Startup and warm-up

A JVM starts more slowly than a native binary, and it runs **slowest at the start**, while the JIT compiler is still finding the hot code ([JIT](https://balaji1202.github.io/java.info/jit.html)). In our load tests, a fresh API instance was much slower for its first few thousand requests than it was a few seconds later. Plan for it: let traffic ramp up onto new instances, expect autoscaling to react with a delay, and discard the first seconds of any benchmark. [The load test](info:load-test) shows how big the effect was.

## Summary

- Multi-stage build: compile with Maven and a JDK, ship classes and jars on a JRE, as a non-root user.
- Copy `pom.xml` and resolve dependencies before copying the source, so the layer is cached.
- Use the exec form of `ENTRYPOINT`, so the JVM is process 1 and receives `SIGTERM`. The shell form gave us a 10-second wait and a `SIGKILL`.
- The default heap is 25% of the container's memory. Raise it with `MaxRAMPercentage`, but leave room for memory outside the heap.
- `jlink` cut the runtime from 191 MB to 61 MB here, but test the minimized runtime end to end: `jdeps` misses code loaded at runtime.
- In Compose, wait for health, reach services by name, and don't assume process ids are unique.
