importance: 4

---

# What will the JVM choose?

A service runs in a container limited to **1 GB of memory and 2 CPUs**, started with plain `java -jar app.jar`, no heap or collector flags.

1. Predict its maximum heap size and its collector.
2. Check your prediction: `docker run --rm -m 1g --cpus=2 eclipse-temurin:25-jdk java -XX:+PrintFlagsFinal -version` and look at `MaxHeapSize`, `UseG1GC`, and `UseSerialGC`.
3. The service keeps a 300 MB cache and has a p99 target of 50 ms. Which flags would you set, and why?
