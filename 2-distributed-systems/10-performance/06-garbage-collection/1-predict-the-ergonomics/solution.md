1. The default heap is a quarter of the container's memory: **256 MB**. And 1 GB is below the roughly 2 GB the JVM requires to treat a machine as server-class, so it picks **Serial**, even with 2 CPUs.

2. A typical run:

```
$ docker run --rm -m 1g --cpus=2 eclipse-temurin:25-jdk java -XX:+PrintFlagsFinal -version | grep -E ' MaxHeapSize | UseG1GC | UseSerialGC '
   size_t MaxHeapSize                              = 268435456                                 {product} {ergonomic}
     bool UseG1GC                                  = false                                     {product} {default}
     bool UseSerialGC                              = true                                      {product} {ergonomic}
```

3. With the defaults, the 300 MB cache doesn't even fit in the 256 MB heap: the service would fail with `OutOfMemoryError` as the cache fills. Something like:

```bash
java -XX:+UseG1GC -Xms640m -Xmx640m -jar app.jar
```

- `-Xmx640m` (about 62% of the limit) fits the 300 MB cache plus room for request garbage, and leaves about 380 MB for metaspace, thread stacks, code, and buffers. Then check the process's real memory under load and adjust: a framework-heavy service may need more non-heap room.
- `-Xms` equal to `-Xmx` avoids starting small and resizing (the Serial run in the article was stuck at 23 MB).
- G1 instead of Serial, because Serial collects the old generation with one thread while everything waits. With a 300 MB cache whose entries are replaced over time, those full collections would take hundreds of milliseconds and break the 50 ms target.
- And keep watching G1's GC share of CPU: the cache is a large live set, which is exactly what made G1 mark continuously in the article. If it does, the choices are more heap (if the container limit allows it) or a later marking threshold (task 3).

The general lesson: in a container, don't rely on the defaults. Write the heap and the collector into your deployment, where the next person can see them.
