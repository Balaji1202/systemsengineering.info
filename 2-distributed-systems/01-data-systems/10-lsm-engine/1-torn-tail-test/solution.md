Record `i` ends at a known offset (the sum of the encoded lengths so far), so for each cut we know exactly how many records are complete.

```java
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;

public class TornTailTest {
    public static void main(String[] args) throws Exception {
        Path dir = Files.createTempDirectory("lsm-torn");
        int[] ends = new int[21];                        // byte offset where record i ends
        try (Lsm db = new Lsm(dir, 1, true, 1 << 20)) {  // big memtable: everything stays in the WAL
            for (int i = 0; i < 20; i++) {
                String key = "order:" + i;
                byte[] value = ("{\"total\":" + i + "}").getBytes();
                db.put(key, value);
                ends[i + 1] = ends[i] + Lsm.encode(key, value).length;
            }
        }
        byte[] wal = Files.readAllBytes(dir.resolve("wal.log"));

        for (int cut = 0; cut <= wal.length; cut++) {
            Path copy = Files.createTempDirectory("lsm-cut");
            Files.write(copy.resolve("wal.log"), Arrays.copyOf(wal, cut));   // a crash mid-append
            int complete = 0;
            while (complete < 20 && ends[complete + 1] <= cut) complete++;
            try (Lsm db = new Lsm(copy, 1, true, 1 << 20)) {
                for (int i = 0; i < 20; i++) {
                    boolean present = db.get("order:" + i) != null;
                    if (present != (i < complete)) {
                        throw new AssertionError("cut at " + cut + ": order:" + i + " present=" + present);
                    }
                }
            }
        }
        System.out.println("recovered exactly the complete records at all " + (wal.length + 1) + " cut points");
    }
}
```

```bash
javac -d out Lsm.java TornTailTest.java && java -cp out TornTailTest
```

```
recovered exactly the complete records at all 541 cut points
```

The test exercises every branch of `readRecord`: a cut inside the 8-byte header (the `EOFException` from `readInt`), a cut inside the key or value (the `EOFException` from `readFully`), and a cut exactly on a record boundary (a clean end of file). Truncation can't produce a wrong length field, but a corrupted byte can, which is why `readRecord` also rejects absurd lengths instead of trying to allocate them. Real engines go one step further and store a checksum with each record, so any corruption, not just truncation, is detected.
