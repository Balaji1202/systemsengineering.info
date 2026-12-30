```bash
for m in 256m 512m 1g; do
  docker run --rm --memory=$m --entrypoint java scheduler:1.0 \
      -XX:+PrintFlagsFinal -version 2>/dev/null | grep -E ' MaxHeapSize '
done
```

The image's `JAVA_TOOL_OPTIONS` applies `-XX:MaxRAMPercentage=75` to every `java` started in it (the JVM prints `Picked up JAVA_TOOL_OPTIONS` on stderr), so the heap is three quarters of the limit: 192 MB, 384 MB and 768 MB. With a 512 MB limit we measured `MaxHeapSize = 402653184`, which is 384 MB. Without the option, the default is 25%: 128 MB at 512 MB.

At 100%, the heap alone may grow to the container's limit, while thread stacks, metaspace, the code cache, GC structures and direct buffers need memory on top of it. The total goes over the limit and the kernel kills the process with exit code 137, with no `OutOfMemoryError` and no log line to explain it. 75% leaves a quarter for everything else; whether that's enough depends on the app, so measure the process's real memory use under load (`docker stats`) and adjust.
