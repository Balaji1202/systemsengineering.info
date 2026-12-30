Replace the last `printf` in `main` with:

```java
System.out.printf("1,000 users, raw:     JSON %,d, MessagePack %,d, Protobuf %,d bytes%n",
        jsonAll.size(), msgAll.size(), protoAll.size());
System.out.printf("1,000 users, gzipped: JSON %,d, MessagePack %,d, Protobuf %,d bytes%n",
        gzip(jsonAll.toByteArray()).length, gzip(msgAll.toByteArray()).length,
        gzip(protoAll.toByteArray()).length);
```

```
1,000 users, raw:     JSON 69,781, MessagePack 56,780, Protobuf 43,780 bytes
1,000 users, gzipped: JSON 7,690, MessagePack 7,669, Protobuf 6,073 bytes
```

After compression, the formats are within about 20% of each other: gzip removes the repeated field names that made JSON big. (These records are very repetitive, so they compress unusually well; real data shrinks less, but the gap still narrows.)

So for a compressed public API, size alone rarely justifies Protobuf; you'd give up readability, easy debugging, and universal client support. It becomes worth it when you need what a schema gives you (generated types in several languages, enforced compatibility rules, breaking-change checks in CI), when parsing CPU matters at high message rates, or when payloads can't be compressed cheaply (many tiny messages, each compressed separately).
