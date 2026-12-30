importance: 4

---

# Size the container

Under a realistic load test, one orders API pod measured:

- CPU: 0.3 cores on average, 0.9 cores at the 99th percentile of 1-second samples.
- Memory (container working set): 420 MB after warm-up, 470 MB peak.
- JVM flags: `-XX:MaxRAMPercentage=75`.

Choose the CPU request and limit, the memory request and limit, and explain each choice and the QoS class that results. Then check: with your memory limit, how large will the JVM's maximum heap be?
