# Storage engines

When you `INSERT` a row, something decides how those bytes reach disk and how they're found again. That's the **storage engine**, and every database sits on one. Two designs dominate, and almost every database you'll meet uses one of them. Knowing which one is under your database explains why it's fast at what it's fast at, and why words like *compaction* and *WAL* show up in so many incident reports.

## Design 1: update in place (the B-tree)

You met the B-tree in [indexes](info:indexes) and saw Postgres's pages in [how Postgres stores data](info:postgres-storage). Data lives in fixed-size **pages** (Postgres uses 8 KB) arranged in a shallow tree. To change a value, the engine finds the right page, modifies it, and writes the page back **where it was**.

Reads follow a short path from the root down: three or four page reads find any key among millions. Range queries are cheap, because neighboring keys sit in neighboring pages.

Overwriting a page in place is dangerous: a crash halfway through can leave a page half old, half new. So the engine first appends a description of the change to a **write-ahead log** (WAL) and flushes it, and only later writes the page itself. After a crash, it replays the log ([crash safety](info:crash-safety) showed this in Postgres).

- **Strengths:** fast, predictable reads; good range queries; each key lives in exactly one place, which makes transactions and locking simpler.
- **Costs:** writes land on pages scattered across the disk (**random I/O**), and each change is written twice: once to the log and once to the page. Updating 100 bytes rewrites a whole 8 KB page.

## Design 2: append and merge (the LSM-tree)

A **log-structured merge-tree** (LSM-tree) never updates anything in place.

![An LSM-tree's write and read paths](storage-engines-lsm-paths.svg)

1. A write is appended to a **write-ahead log** for crash safety, then inserted into an in-memory sorted structure, the **memtable**.
2. When the memtable gets big (a few megabytes to tens of megabytes), it's written to disk in one sequential pass as an immutable sorted file: an **SSTable** (sorted string table). Then a fresh memtable starts, and the old log can be deleted.
3. A delete can't erase anything from an immutable file, so it's written as a special marker, a **tombstone**, that says "this key is gone".
4. To read a key: check the memtable, then each SSTable from **newest to oldest**, and stop at the first hit. A tombstone means "deleted".
5. In the background, **compaction** merges SSTables into fewer, larger ones, keeping only the newest version of each key and dropping tombstones once no older file can contain the key.

RocksDB, LevelDB, Cassandra, ScyllaDB, HBase, and many others work this way.

- **Strengths:** writes are fast, because they're sequential appends. Sorted immutable files compress well.
- **Costs:** a read may have to check several files (**read amplification**). Compaction rewrites the same data several times over its life (**write amplification**) and uses disk bandwidth in the background. Deleted and overwritten data takes up space until compaction catches up (**space amplification**).

## Making LSM reads fast

Two ideas keep LSM reads practical.

**A sparse index.** An SSTable is sorted, so it doesn't need an index entry for every key. It keeps, in memory, every Nth key and its file offset. To find a key, binary-search that small index for the block that could hold it, then read and scan just that block.

**A Bloom filter** per SSTable. A Bloom filter is a compact bit array that answers "could this key be in this file?" with either **definitely not** or **maybe**. It can say "maybe" wrongly, but never "no" wrongly, so skipping a file on "no" is always safe.

It works like this. To add a key, compute `k` hash positions in a bit array and set those bits. To check a key, look at the same `k` positions: if any bit is 0, the key was never added. If all are 1, the key was probably added, unless other keys happened to set those same bits.

```java
import static java.nio.charset.StandardCharsets.UTF_8;

public class BloomDemo {
    /** About 10 bits per key and 7 probes. */
    static final class BloomFilter {
        private final long[] bits;
        private final int size;

        BloomFilter(int expectedKeys, int bitsPerKey) {
            size = expectedKeys * bitsPerKey;
            bits = new long[(size + 63) / 64];
        }

        void add(String key) {
            long h = hash(key);
            int h1 = (int) h, h2 = (int) (h >>> 32);
            for (int i = 0; i < 7; i++) {
                int bit = Math.floorMod(h1 + i * h2, size);   // 7 positions from one 64-bit hash
                bits[bit >>> 6] |= 1L << bit;
            }
        }

        boolean mightContain(String key) {
            long h = hash(key);
            int h1 = (int) h, h2 = (int) (h >>> 32);
            for (int i = 0; i < 7; i++) {
                int bit = Math.floorMod(h1 + i * h2, size);
                if ((bits[bit >>> 6] & (1L << bit)) == 0) return false;   // definitely absent
            }
            return true;                                                  // maybe present
        }

        static long hash(String key) {   // 64-bit FNV-1a
            long h = 0xcbf29ce484222325L;
            for (byte b : key.getBytes(UTF_8)) {
                h ^= b;
                h *= 0x100000001b3L;
            }
            return h;
        }
    }

    public static void main(String[] args) {
        int n = 100_000;
        BloomFilter filter = new BloomFilter(n, 10);
        for (int i = 0; i < n; i++) filter.add("order:" + i);

        int missed = 0;
        for (int i = 0; i < n; i++) if (!filter.mightContain("order:" + i)) missed++;

        int falsePositives = 0;
        for (int i = 0; i < n; i++) if (filter.mightContain("missing:" + i)) falsePositives++;

        System.out.printf("filter size: %,d bytes for %,d keys%n", filter.bits.length * 8, n);
        System.out.printf("present keys reported absent: %d%n", missed);
        System.out.printf("absent keys reported maybe present: %,d of %,d (%.2f%%)%n",
                falsePositives, n, 100.0 * falsePositives / n);
    }
}
```

```
filter size: 125,000 bytes for 100,000 keys
present keys reported absent: 0
absent keys reported maybe present: 836 of 100,000 (0.84%)
```

For about 1.25 bytes per key, the filter rules out 99% of files that don't hold a key, without touching the disk. That matters most for the LSM-tree's worst case: looking up a key that **doesn't exist**, which would otherwise have to search every SSTable. With ten SSTables, a missing key costs ten file reads without filters, and about 0.1 with them.

Bloom filters and compaction attack the same problem from two sides. Filters make many files cheap to skip; compaction keeps the number of files small and reclaims the space of old versions. Real engines do both.

## The pattern behind both: log first

Notice that both designs keep a write-ahead log. The recipe shows up everywhere: databases, message brokers, file systems, and (as you'll see in [replication](info:replication)) the way one database copies itself to another:

1. Append the change to a log and flush it to disk.
2. Acknowledge the write.
3. Apply it to the real structure later.
4. After a crash, replay the log.

The order is what makes it durable: a write is acknowledged only once it's in the log on disk. And "on disk" means the program asked the operating system to flush it (`fsync`, or `FileChannel.force` in Java). A plain `write` only reaches the OS's memory cache, which a power cut erases.

```warn header="Written is not durable"
`OutputStream.write` and even `flush()` only hand bytes to the operating system. To make them survive a power loss, call `FileChannel.force(false)` (or open the file with `StandardOpenOption.DSYNC`). And because each flush waits for the device, engines batch them: **group commit** makes one flush cover many concurrent writers.
```

## Choosing between them

| You need | Lean towards |
|---|---|
| Read-heavy point and range queries, transactions | B-tree (Postgres, MySQL's InnoDB, SQLite) |
| Very high write rates: events, metrics, logs, time series | LSM-tree (RocksDB, Cassandra, ScyllaDB) |
| Predictable latency without background merge spikes | B-tree |
| Compact storage, good compression | LSM-tree |

Neither wins everywhere. When compaction falls behind on an LSM store, reads slow down and disk use grows until writes stall. B-trees suffer from page splits, fragmentation, and (in Postgres) bloat that `VACUUM` must clean up. Know which engine sits under the database you run, because its failure modes are yours.

## What goes wrong in real systems

- **Compaction falling behind** on an LSM store: growing read latency, growing disk use, then write stalls.
- **Tombstone build-up:** a table with many deletes makes reads wade through markers. Queue-like workloads on Cassandra are the classic case.
- **Treating a write as durable when it's only in the OS cache.**
- **Disk full at the worst moment.** Compaction needs free space to write the merged file before it deletes the old ones.

## Summary

- B-trees update fixed-size pages in place: predictable reads, random writes, every change written twice (log and page).
- LSM-trees append to a log and a memtable, flush sorted immutable SSTables, and merge them with compaction: fast writes, reads that may check several files.
- Deletes in an LSM-tree are tombstones, removed by compaction once no older file can hold the key.
- A sparse index finds the block within an SSTable; a Bloom filter (about 10 bits per key, about 1% false positives) skips files that can't hold the key, with no false negatives.
- Both engines rely on the same pattern: log the change and flush it before acknowledging; replay the log after a crash.

To go further, the optional deep dives [build an LSM storage engine](info:lsm-engine) and [measure the LSM engine](info:lsm-experiments) build one in about 300 lines of Java and measure every claim above.
