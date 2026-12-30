The three problems:

1. **Cache order.** `COPY . .` comes before the dependency download, so any change to any file invalidates the layer and every step after it, and Maven downloads everything again.
2. **A secret in a layer.** The `COPY settings-with-token.xml` layer contains the token forever. The `rm` in a later step only hides it. Anyone who can pull the image can extract it.
3. **The build tools ship to production.** The final image is the Maven image: a full JDK, Maven, the sources and the local repository, all running as root. That's hundreds of megabytes of extra software to patch and scan, and more for an attacker to use.

A fixed version:

```dockerfile
FROM maven:3-eclipse-temurin-25 AS build
WORKDIR /src
COPY pom.xml .
RUN --mount=type=secret,id=maven_settings,target=/root/.m2/settings.xml \
    mvn -B dependency:go-offline
COPY src/ src/
RUN --mount=type=secret,id=maven_settings,target=/root/.m2/settings.xml \
    mvn -B -o package -DskipTests

FROM eclipse-temurin:25-jre
RUN useradd --system --uid 10001 app
WORKDIR /app
COPY --from=build /src/target/orders.jar orders.jar
USER 10001
ENTRYPOINT ["java", "-XX:MaxRAMPercentage=75", "-jar", "orders.jar"]
```

Build it with the secret passed in from a file that isn't in the build context:

```bash
docker build --secret id=maven_settings,src=$HOME/.m2/settings-with-token.xml -t orders:$(git rev-parse --short HEAD) .
```

- `pom.xml` is copied and dependencies are resolved first, so code changes reuse that layer.
- `RUN --mount=type=secret` makes the file available during that one step only; it's never written to a layer.
- The runtime stage has a JRE, the jar and a non-root user, nothing else. In practice, also pin both base images to a version or digest.

Add `settings-with-token.xml` and `.git/` to `.dockerignore` so they can't end up in the build context at all.
