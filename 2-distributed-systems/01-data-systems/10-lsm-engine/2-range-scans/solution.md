In `Lsm`, merge every source from oldest to newest into one `TreeMap`, so newer entries replace older ones, then drop tombstones:

```java
/** All live keys in [from, to), in order. */
public synchronized TreeMap<String, byte[]> scan(String from, String to) throws IOException {
    TreeMap<String, Entry> merged = new TreeMap<>();
    for (SSTable t : tables) merged.putAll(t.readRange(from, to));   // oldest first: newer wins
    merged.putAll(mem.subMap(from, to));
    TreeMap<String, byte[]> live = new TreeMap<>();
    merged.forEach((k, e) -> { if (!e.deleted()) live.put(k, e.value()); });
    return live;
}
```

In `SSTable`, start at the block that could hold `from` and stop at the first key past `to`:

```java
/** Records with from <= key < to: start at the block that could hold 'from', stop past 'to'. */
TreeMap<String, Entry> readRange(String from, String to) throws IOException {
    TreeMap<String, Entry> out = new TreeMap<>();
    int i = Collections.binarySearch(indexKeys, from);
    if (i < 0) i = Math.max(0, -i - 2);
    if (indexOffsets.isEmpty()) return out;
    try (FileChannel ch = FileChannel.open(path, READ)) {
        ch.position(indexOffsets.get(i));
        var in = new DataInputStream(new BufferedInputStream(Channels.newInputStream(ch), 1 << 16));
        Object[] rec;
        while ((rec = readRecord(in)) != null) {
            String key = (String) rec[0];
            if (key.compareTo(to) >= 0) break;          // sorted: nothing further can match
            if (key.compareTo(from) >= 0) out.put(key, new Entry((byte[]) rec[1]));
        }
    }
    return out;
}
```

A test with an overwrite in a newer table, a tombstone, and a key still in the memtable:

```java
import java.nio.file.Files;

public class ScanTest {
    public static void main(String[] args) throws Exception {
        try (Lsm db = new Lsm(Files.createTempDirectory("lsm-scan"), 0, true, 2048)) {
            for (int i = 0; i < 500; i++) db.put("order:%04d".formatted(i), ("v1-" + i).getBytes());
            db.put("order:0105", "v2-105".getBytes());     // overwrite in a newer table
            db.delete("order:0107");                        // tombstone
            db.flush();
            db.put("order:0108", "v3-108".getBytes());     // still in the memtable
            var result = db.scan("order:0104", "order:0110");
            result.forEach((k, v) -> System.out.println(k + " = " + new String(v)));
            System.out.println(db.tableCount() + " tables");
        }
    }
}
```

```
order:0104 = v1-104
order:0105 = v2-105
order:0106 = v1-106
order:0108 = v3-108
order:0109 = v1-109
8 tables
```

`0105` shows its newer value, `0107` is gone, and `0108` comes from the memtable. This version collects the whole range in memory; real engines instead run a **merging iterator**, one cursor per table plus the memtable, always advancing the smallest key, so a scan of millions of keys streams in constant memory.
