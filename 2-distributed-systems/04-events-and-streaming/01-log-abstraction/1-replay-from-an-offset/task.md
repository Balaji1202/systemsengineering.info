importance: 5

---

# Replay from an offset

Write `Replay.java`, a Java program that takes a partition, a starting offset and a count, and prints that many records of the `orders` topic from that point, with their offsets:

```bash
java -cp "lib/*" -Dorg.slf4j.simpleLogger.defaultLogLevel=warn Replay.java 1 500 3
```

```
500: OrderPlaced 500
501: OrderPlaced 501
502: OrderPlaced 502
```

Use the partition where `FirstProducer` put its records. Run it twice: does the second run print the same records? Why?

Hint: a `KafkaConsumer` can be told exactly which partition to read with `assign`, and where to start with `seek`.
