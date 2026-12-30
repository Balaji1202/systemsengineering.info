With the Dockerfile as written, the second build shows `CACHED` for the base images, `COPY pom.xml .` and `RUN mvn -B -q dependency:go-offline`. Only `COPY src ./src` and the steps after it run again, and the runtime stage reuses its `useradd` layer.

Move `COPY src ./src` up, and any source change invalidates that layer *and every layer after it*, including the dependency download. Every build re-downloads all the jars, which is slow and, in CI, multiplied by every commit. Order Dockerfile steps from least to most frequently changing.
