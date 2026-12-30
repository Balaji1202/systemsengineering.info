# Container images, layers and registries

A container image rests on two ideas: content is named by its hash, and what's stored never changes. An image is an **immutable, content-addressed bundle** of filesystem layers plus a little metadata, stored in a **registry**.

[Namespaces](info:namespaces) gave a container its own view of the filesystem, and that view has to come from somewhere: it's the image, unpacked into a directory. [Docker for Java applications](https://balaji1202.github.io/java.info/docker.html) showed how to write a multi-stage Dockerfile. This article looks at what the build produces, and why that explains fast builds, safe rollbacks and leaked secrets.

## A layer is a tarball named by its hash

An image is a stack of **layers**. Each layer is a tar archive of the files that one build step added or changed. A layer's name is the **SHA-256 hash of its bytes**, called its **digest**.

You can see what that buys with nothing but `tar` and `sha256sum`. In any Linux shell (`docker run --rm -it debian:trixie-slim bash` will do), build two "layers" by hand: a 2 MB stand-in for the operating system, and a one-line application.

```bash
cd /tmp
mkdir -p base/etc app/app
head -c 2000000 /dev/urandom > base/etc/os-files.bin
echo 'System.out.println("orders v1");' > app/app/Main.java

layer() {
  tar --sort=name --mtime='2020-01-01' --owner=0 --group=0 --numeric-owner -cf $1.tar -C $2 .
  printf "%-5s %s  %9s bytes\n" $1 $(sha256sum $1.tar | cut -c1-16) $(stat -c %s $1.tar)
}
layer base base
layer app app
```

```
base  180af48e179ef579    2007040 bytes
app   9e9694f2042e0967      10240 bytes
```

The flags make the archive **deterministic**: sorted file names, a fixed timestamp, fixed owners. Without them, two archives of the same files would differ in metadata and get different hashes. Your `base` digest will differ from this one because its content is random; everything else should match.

Change one line of the application and build the app layer twice more:

```bash
echo 'System.out.println("orders v2");' > app/app/Main.java
layer app2 app
layer app3 app
```

```
app2  56405ec329ff6e09      10240 bytes
app3  56405ec329ff6e09      10240 bytes
```

Three properties fall out of this:

1. **Immutability.** A digest names exact bytes. Change the content and you get a new name; you can't change what an existing name means.
2. **Sharing and caching.** The base layer didn't change, so its digest didn't either. Two images that use the same base store and download it once. A new release uploads only the layers that changed.
3. **Verification.** Anyone can recompute the hash of what they downloaded. If it matches the digest, it's exactly what was pushed.

## What a real image is made of

A real image adds two small JSON documents to the layers:

- A **config** with the metadata: the entrypoint, environment variables, the user to run as, the working directory.
- A **manifest** listing the config's digest and each layer's digest, in order.

Most public images go one level higher with an **image index**: one manifest per CPU architecture, so that the same name works on an x86 server and an ARM laptop. The registry and your container runtime pick the right one.

![An image tag points to an index, which points to per-architecture manifests, which point to a config and a stack of layers](container-images-structure.svg)

`docker buildx imagetools inspect` shows the index for any public image:

```bash
docker buildx imagetools inspect eclipse-temurin:25-jre
```

```
Name:      docker.io/library/eclipse-temurin:25-jre
MediaType: application/vnd.oci.image.index.v1+json
Digest:    sha256:daac5882d913911e9e6a8636545b89fa774963a97a2f18f57825d288246ff15a

Manifests:
  Name:        docker.io/library/eclipse-temurin:25-jre@sha256:b70934a420eb...
  MediaType:   application/vnd.oci.image.manifest.v1+json
  Platform:    linux/amd64
  ...
```

You'll see a different digest: the publisher rebuilds this tag regularly. That observation is the subject of the next section but one.

When a container starts, the runtime stacks the layers with an **overlay filesystem**: the lower layers are read-only, and a thin writable layer on top catches everything the container writes. A hundred containers from one image share one copy of the layers on disk. When a container is removed, its writable layer goes with it, which is why nothing a container writes to its own filesystem survives a restart.

## Build steps create layers, and the cache follows them

In a Dockerfile, every `RUN`, `COPY` and `ADD` produces a layer. Here's a small orders service with one dependency (Jackson). Make a project folder with a `src/` folder for the code and a `lib/` folder for the jars. The service answers one URL with a JSON order; save it as `src/OrdersApi.java`:

```java
import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.util.Map;

public class OrdersApi {
    public static void main(String[] args) throws Exception {
        ObjectMapper json = new ObjectMapper();
        HttpServer server = HttpServer.create(new InetSocketAddress(8080), 0);
        server.createContext("/orders/42", exchange -> {
            byte[] body = json.writeValueAsBytes(Map.of("id", 42, "status", "shipped"));
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            exchange.sendResponseHeaders(200, body.length);
            exchange.getResponseBody().write(body);
            exchange.close();
        });
        server.start();
        System.out.println("orders v1 listening on 8080");
    }
}
```

Download Jackson's three jars from Maven Central into `lib/`:

```bash
M=https://repo1.maven.org/maven2/com/fasterxml/jackson/core
curl -sSfL -o lib/jackson-databind-2.23.1.jar $M/jackson-databind/2.23.1/jackson-databind-2.23.1.jar
curl -sSfL -o lib/jackson-core-2.23.1.jar $M/jackson-core/2.23.1/jackson-core-2.23.1.jar
curl -sSfL -o lib/jackson-annotations-2.23.jar $M/jackson-annotations/2.23/jackson-annotations-2.23.jar
```

And the `Dockerfile`, next to the two folders:

```dockerfile
FROM eclipse-temurin:25-jdk AS build
WORKDIR /src
COPY lib/ lib/
COPY src/ src/
RUN javac -cp 'lib/*' -d classes src/*.java

FROM eclipse-temurin:25-jre
RUN useradd --system --uid 10001 app
WORKDIR /app
COPY --from=build /src/lib/ lib/
COPY --from=build /src/classes/ classes/
USER 10001
ENTRYPOINT ["java", "-cp", "classes:lib/*", "OrdersApi"]
```

`docker history` lists the final image's layers, newest first:

```bash
docker build -t orders:v1 .
docker history orders:v1 --format '{{.Size}}\t{{.CreatedBy}}' | head -6
```

```
0B	ENTRYPOINT ["java" "-cp" "classes:lib/*" "Or…
0B	USER 10001
4.1kB	COPY /src/classes/ classes/ # buildkit
2.42MB	COPY /src/lib/ lib/ # buildkit
0B	WORKDIR /app
32.8kB	RUN /bin/sh -c useradd --system --uid 10001 …
```

`docker run --rm -p 8080:8080 orders:v1` starts it, and `curl localhost:8080/orders/42` answers `{"status":"shipped","id":42}` (stop it with Ctrl+C). Your code is a 4 KB layer. The dependencies are a separate 2.4 MB layer below it, and the JRE and operating system are further down. Only the build stage's *output* reaches the final image: the JDK, the sources and the compiler stay in the `build` stage.

Docker reuses a cached layer when the instruction **and everything before it** are unchanged (for `COPY`, "unchanged" means the copied files have the same content). The first step that misses the cache rebuilds, and so does every step after it. Change one line in `OrdersApi.java` (say, `v1` to `v2` in the message) and rebuild:

```bash
docker build --progress=plain -t orders:v2 . 2>&1 | grep -E 'CACHED|^#[0-9]+ \[' 
```

```
#9 [build 3/5] COPY lib/ lib/
#9 CACHED
#10 [build 4/5] COPY src/ src/
#11 [build 5/5] RUN javac -cp 'lib/*' -d classes src/*.java
#13 [stage-1 2/5] RUN useradd --system --uid 10001 app
#13 CACHED
#14 [stage-1 4/5] COPY --from=build /src/lib/ lib/
#14 CACHED
#15 [stage-1 5/5] COPY --from=build /src/classes/ classes/
```

(Trimmed.) The dependency layer came from the cache; only the source copy, the compile and the final classes layer were redone. Compare the layer digests of the two images:

```bash
docker image inspect orders:v1 --format '{{json .RootFS.Layers}}' | tr ',' '\n' | tail -2
docker image inspect orders:v2 --format '{{json .RootFS.Layers}}' | tr ',' '\n' | tail -2
```

```
"sha256:1c34878bbdded6d77fb9e435ea7af52b6fcfccd13e1b67949ed6d11f23a167ac"
"sha256:996486afbaab36129e5deda6d62ae678d5848e6a2e2e4ccafa922bcbb7950b2c"]

"sha256:1c34878bbdded6d77fb9e435ea7af52b6fcfccd13e1b67949ed6d11f23a167ac"
"sha256:3f5df056eed24c199c1b62c04e8580afab4bed114bf3e07c8779501ff5b3ba65"]
```

Same dependency layer, new classes layer. Pushing `v2` uploads 4 KB; a server that already has `v1` downloads 4 KB.

The rule for writing Dockerfiles follows directly: **order steps from least to most frequently changed**. In a Maven build, that means copying `pom.xml` and downloading dependencies before copying `src/`, as the java.info Dockerfile does.

## Tags move, digests don't

A **tag** such as `orders:v2`, `postgres:18` or `latest` is a label that points to a digest, and anyone with push access can repoint it. The `eclipse-temurin:25-jre` tag above is rebuilt whenever the publisher patches the operating system, so the same tag names different bytes from one week to the next. A **digest** reference, `orders@sha256:3f5d…`, can never change meaning.

Consequences:

- **`latest` isn't a version.** It means "whatever was pushed last". Two deploys an hour apart can run different code under the same name, and after an incident nobody can say what was running.
- **Tag each build with something unique**, like the git commit SHA. That's what the java.info [CI workflow](https://balaji1202.github.io/java.info/ci.html) does with `${{ github.sha }}`.
- **Deploy by digest** where it matters. A digest proves that production runs the exact bytes you tested; [Build once, promote everywhere](info:build-once-promote) relies on that.
- **Pin base images** to a specific version (`eclipse-temurin:25.0.5.1_2-jre`) or a digest, and update them on purpose. An unpinned base changes underneath you and breaks a build on a Friday afternoon. Tools like Dependabot or Renovate open pull requests when the pinned version has an update, so pinning doesn't mean never patching.

## Registries

A **registry** (Docker Hub, GitHub Container Registry, Amazon ECR, Google Artifact Registry) stores blobs by digest and serves manifests by tag or digest. A pull fetches the manifest, then downloads only the layers the machine doesn't already have.

Practical consequences:

- A large base image costs bandwidth once per machine, not once per deploy.
- A pull failure (`ImagePullBackOff` in Kubernetes) is usually a typo in the tag or missing credentials for a private registry.
- Registries keep everything until told otherwise. Set a **retention policy** that deletes old untagged images, or storage costs grow forever.

## Layers never forget

A later layer can *hide* a file from an earlier one, but it can't remove it from the earlier layer's tarball. Deleting a file in a later step only adds a marker (a "whiteout" file) on top.

Here's a mistake that ships to production more often than anyone admits. In a new empty folder, save a fake credential with `echo 'DB_PASSWORD=not-a-real-password' > db.env`, and next to it this `Dockerfile`:

```dockerfile
FROM eclipse-temurin:25-jre
COPY db.env /app/db.env
RUN echo "configure something with the password" && rm /app/db.env
```

Build it with `docker build -t leaky .`. The running container doesn't see the file: `docker run --rm leaky ls -A /app` prints nothing. Now export the image and search its layers:

```bash
docker save leaky -o leaky.tar
mkdir out && tar -xf leaky.tar -C out
for blob in out/blobs/sha256/*; do
  tar -tf "$blob" 2>/dev/null | grep -q app/db.env && tar -xOf "$blob" app/db.env
done
```

```
DB_PASSWORD=not-a-real-password
```

Anyone who can pull the image can do this. Secrets never belong in an image. They're supplied when the container starts ([Configuration and secrets in production](https://balaji1202.github.io/java.info/prod-config.html)); if a build step really needs one, Docker's `RUN --mount=type=secret` provides it to that step without writing it into a layer. [Secrets management](info:secrets-management) goes further.

```warn header="Treat a leaked secret as compromised"
If a secret was ever in an image that was pushed, rebuilding without it doesn't help: older images, caches and anyone who pulled them still have it. Rotate the secret.
```

Size is the other thing layers never forget. Every package in an image is software that can have vulnerabilities and has to be scanned and patched. Smaller bases (a JRE-only image instead of a JDK, a "distroless" image, a custom runtime built with `jlink`) contain less to attack and pull faster when a service scales up.

## Summary

- An image is a stack of layers (tarballs named by their SHA-256 digest), a config, and a manifest that lists them; multi-architecture images add an index on top.
- Content addressing makes images immutable, shareable and verifiable: a changed file means a new layer digest, and unchanged layers are reused.
- Each `RUN`, `COPY` and `ADD` creates a layer. The build cache stops at the first changed step, so order a Dockerfile from least to most frequently changed.
- Tags are movable labels; digests are identities. Tag builds with the commit SHA, deploy by digest where it matters, and pin base images.
- A file deleted in a later layer is still in the earlier one. Never put secrets in an image.
