deep: true

---

# Measure the LSM engine

This is a deep dive: it benchmarks the engine built in [build an LSM storage engine](info:lsm-engine), so read that first. You can skip it and continue with the next chapter, [replication](info:replication).

[Storage engines](info:storage-engines) made three claims about LSM-trees: durability is expensive, Bloom filters make missing keys cheap, and compaction keeps reads fast. Here we test each one with the `Lsm` class from the previous article, under random key order like real traffic, and look at what the numbers say.

## Experiment 1: the price of durability

`LsmBench`, saved next to `Lsm.java`, writes small values under three `force` policies, then runs the read experiments:

```java
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;
import java.util.Random;

public class LsmBench {
    static final byte[] VALUE = "{\"status\":\"PAID\"}".getBytes();

    public static void main(String[] args) throws IOException {
        durability();
        List<String> keys = new ArrayList<>();
        for (int i = 0; i < 400_000; i++) keys.add("order:%07d".formatted(i));
        Collections.shuffle(keys, new Random(7));            // random insert order, like real traffic
        bloomOnMissingKeys(keys);
        compaction(keys);
    }

    static void durability() throws IOException {
        System.out.println("Experiment 1: the price of durability");
        record Policy(String name, int syncEvery, int writes) {}
        for (Policy p : List.of(new Policy("force every write", 1, 1_000),
                                new Policy("force every 1,000 writes", 1_000, 200_000),
                                new Policy("never force", 0, 200_000))) {
            Path dir = Files.createTempDirectory("lsm");
            try (Lsm db = new Lsm(dir, p.syncEvery(), true, 4 << 20)) {
                long t0 = System.nanoTime();
                for (int i = 0; i < p.writes(); i++) db.put("order:" + i, VALUE);
                double ms = (System.nanoTime() - t0) / 1e6;
                System.out.printf("  %-26s %,8d writes in %5.0f ms -> %,9.0f writes/s%n",
                        p.name(), p.writes(), ms, p.writes() / ms * 1000);
            }
            deleteAll(dir);
        }
    }

    static void bloomOnMissingKeys(List<String> keys) throws IOException {
        System.out.println("Experiment 2: looking up 20,000 keys that don't exist");
        for (boolean bloom : new boolean[]{false, true}) {
            Path dir = Files.createTempDirectory("lsm");
            try (Lsm db = load(dir, keys, bloom)) {
                long t0 = System.nanoTime();
                for (int i = 0; i < 20_000; i++) db.get("order:x" + i);
                System.out.printf("  %-16s %2d tables, %,6.0f ms, %,7d table reads%n",
                        bloom ? "Bloom filter" : "no Bloom filter", db.tableCount(),
                        (System.nanoTime() - t0) / 1e6, db.tableReads);
            }
            deleteAll(dir);
        }
    }

    static void compaction(List<String> keys) throws IOException {
        System.out.println("Experiment 3: 20,000 lookups of existing keys");
        Random rnd = new Random(1);
        List<String> sample = new ArrayList<>();
        for (int i = 0; i < 20_000; i++) sample.add(keys.get(rnd.nextInt(keys.size())));
        for (boolean bloom : new boolean[]{false, true}) {
            Path dir = Files.createTempDirectory("lsm");
            try (Lsm db = load(dir, keys, bloom)) {
                lookups(db, sample, bloom ? "Bloom filter, before compaction" : "no filter, before compaction");
                if (!bloom) {
                    db.compact();
                    lookups(db, sample, "no filter, after compaction");
                }
            }
            deleteAll(dir);
        }
    }

    static void lookups(Lsm db, List<String> sample, String label) throws IOException {
        db.tableReads = 0;
        long t0 = System.nanoTime();
        for (String k : sample) {
            if (db.get(k) == null) throw new IllegalStateException("lost " + k);
        }
        System.out.printf("  %-32s %2d tables, %,6.0f ms, %.2f table reads per lookup%n", label,
                db.tableCount(), (System.nanoTime() - t0) / 1e6, db.tableReads / (double) sample.size());
    }

    static Lsm load(Path dir, List<String> keys, boolean bloom) throws IOException {
        Lsm db = new Lsm(dir, 0, bloom, 1 << 20);   // 1 MB memtable
        for (String k : keys) db.put(k, VALUE);
        db.flush();
        return db;
    }

    static void deleteAll(Path dir) throws IOException {
        try (var files = Files.walk(dir)) {
            for (Path p : files.sorted(Comparator.reverseOrder()).toList()) Files.delete(p);
        }
    }
}
```

```bash
javac -d out Lsm.java LsmBench.java && java -cp out LsmBench
```

On a MacBook (Apple M5, internal SSD, Java 25), a typical run:

```
Experiment 1: the price of durability
  force every write             1,000 writes in  4839 ms ->       207 writes/s
  force every 1,000 writes    200,000 writes in  2729 ms ->    73,282 writes/s
  never force                 200,000 writes in  1221 ms ->   163,752 writes/s
```

Forcing every write was **about 800 times slower** than never forcing: each `force` took about 5 ms on this machine. How long a flush takes, and how far it reaches, depends on the operating system, the JDK and the drive. On macOS, a plain `fsync` doesn't flush the drive's own write cache (that takes `F_FULLFSYNC`); a server NVMe drive with power-loss protection can flush much faster. Measure yours. Forcing every 1,000 writes recovered most of the speed, at the price that a power cut can lose up to 999 acknowledged writes.

Real databases get both with **group commit**: concurrent writers append their records, one `force` covers all of them, and each writer is acknowledged after that shared flush. That's the reason a Postgres under concurrent load commits far more transactions per second than one flush per commit would allow.

## Experiment 2: Bloom filters and missing keys

400,000 keys, inserted in random order with a 1 MB memtable, make 18 SSTables. Then 20,000 lookups of keys that don't exist:

```
Experiment 2: looking up 20,000 keys that don't exist
  no Bloom filter  18 tables,  1,534 ms, 360,000 table reads
  Bloom filter     18 tables,     39 ms,   2,939 table reads
```

Without filters, every missing key has to be ruled out in all 18 tables: 360,000 block reads. With filters, only false positives cost a read: 2,939 reads is 0.8% of the possible work, close to the 1% a 10-bits-per-key filter predicts. About **40 times faster**, for about 1.25 bytes of memory per key.

## Experiment 3: read amplification and compaction

The same tables, 20,000 lookups of keys that **do** exist:

```
Experiment 3: 20,000 lookups of existing keys
  no filter, before compaction     18 tables,    889 ms, 9.73 table reads per lookup
  no filter, after compaction       1 tables,    143 ms, 1.00 table reads per lookup
  Bloom filter, before compaction  18 tables,    145 ms, 1.07 table reads per lookup
```

Because keys arrived in random order, every table covers the whole key range, so the sparse index can't rule a table out; without filters a lookup reads almost 10 tables on average. Compaction fixed that the hard way, by rewriting everything into one table: one read per lookup, six times faster. Bloom filters achieved nearly the same without rewriting anything.

Real engines use both. Filters keep many tables cheap to skip; compaction keeps the number of tables bounded and reclaims the space taken by overwritten and deleted keys. Compaction's cost is **write amplification**: the same data written again and again in the background.

```smart header="Test with realistic key order"
Insert the keys in sorted order instead and the tables don't overlap: each covers a distinct range, and the sparse index alone rules most of them out. Read amplification nearly disappears, and the benchmark tells you nothing about production. Always benchmark with the access pattern you expect.
```

## What goes wrong

- **Benchmarking with sorted keys,** which hides read amplification.
- **Trusting one machine's `force` timings.** The OS, the JDK and the drive's write cache change them by orders of magnitude.
- **Forcing every write without group commit,** which caps throughput at one flush per write.

## Summary

- On one laptop, forcing every write was about 800 times slower than never forcing; group commit is how databases avoid paying that per transaction.
- Bloom filters cut table reads for missing keys from 360,000 to about 3,000, for about 1.25 bytes of memory per key.
- Compaction cut reads per lookup from 9.7 to 1; filters got nearly the same without rewriting data. Real engines use both.
- Benchmark with the key order and access pattern you expect in production.
