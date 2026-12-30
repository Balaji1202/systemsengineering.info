deep: true

---

# Build an LSM storage engine

This is a deep dive: it builds the LSM-tree described in [storage engines](info:storage-engines) and measures its trade-offs. Its sequel, [measuring the LSM engine](info:lsm-experiments), benchmarks it. You can skip both and continue with the next chapter, [replication](info:replication).

The quickest way to see how a database engine works is to build a small one. This article builds a key-value store with the architecture of RocksDB and LevelDB, about 300 lines of Java with no dependencies. Then we crash the engine on purpose to check that it kept every write it acknowledged.

## The design

- **Record format.** Every record is `[int keyLength][int valueLength + 1][key bytes][value bytes]`. A stored `valueLength + 1` of 0 marks a **tombstone**. The same format is used in the WAL and in SSTables.
- **WAL.** Every write is appended to `wal.log` first. A setting says how often to `force` it to disk: every write, every N writes, or never.
- **Memtable.** A `TreeMap<String, Entry>` holds recent writes, sorted, so flushing is a single in-order walk.
- **SSTables.** When the memtable passes a size limit, it's written to a temporary file, forced to disk, and atomically renamed to `000007.sst`. Only then is the WAL deleted. Each table keeps a **sparse index** (every 64th key and its offset) and a **Bloom filter** in memory.
- **Get.** Memtable first, then SSTables from newest to oldest; the first hit wins; a tombstone means "deleted".
- **Compaction.** Merge all tables into one, keeping the newest version of each key and dropping tombstones.
- **Recovery.** On startup, load the SSTables, then replay the WAL into the memtable. A half-written last record, left by a crash in the middle of an append, is ignored.

## The two paths that matter

The heart of the engine is the order of three steps in `write`: **append to the log, `force` it (per policy), and only then update the memtable.** `FileChannel.write` only hands the bytes to the operating system; until `force(false)` asks the OS to push them to the device (`fsync`, or `fdatasync` for data only), "written" means "in the OS cache". Log first and memory second means that whatever a reader could have seen, recovery can rebuild.

`get` checks the memtable, then each table from newest to oldest, skipping any table whose Bloom filter says "definitely not here". Inside a table, `Collections.binarySearch` over the sparse index finds the block that could hold the key. When the key isn't an index key, it returns `-(insertionPoint) - 1`, so the block that starts *before* the key is `-i - 2`. Getting that off by one is the classic bug here.

## The whole engine

```java
import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.Closeable;
import java.io.DataInputStream;
import java.io.EOFException;
import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.channels.Channels;
import java.nio.channels.FileChannel;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import static java.nio.charset.StandardCharsets.UTF_8;
import static java.nio.file.StandardCopyOption.ATOMIC_MOVE;
import static java.nio.file.StandardOpenOption.*;

/** A tiny log-structured merge-tree: WAL, memtable, SSTables with a sparse index and a Bloom filter. */
public class Lsm implements Closeable {

    /** A value, or a tombstone when value is null. */
    record Entry(byte[] value) {
        boolean deleted() { return value == null; }
    }

    private final Path dir;
    private final int syncEvery;          // force the WAL every N writes; 0 = never
    private final boolean useBloom;
    private final int memLimit;           // flush the memtable when it holds this many bytes
    private final List<SSTable> tables = new ArrayList<>();   // oldest first
    private TreeMap<String, Entry> mem = new TreeMap<>();
    private int memBytes, unsynced, nextTable;
    private FileChannel wal;
    long tableReads;                      // statistics for the experiments

    public Lsm(Path dir, int syncEvery, boolean useBloom, int memLimit) throws IOException {
        this.dir = dir;
        this.syncEvery = syncEvery;
        this.useBloom = useBloom;
        this.memLimit = memLimit;
        Files.createDirectories(dir);
        try (var files = Files.list(dir)) {
            for (Path p : files.filter(f -> f.toString().endsWith(".sst")).sorted().toList()) {
                tables.add(SSTable.load(p, useBloom));
                nextTable = Math.max(nextTable, number(p) + 1);
            }
        }
        replayWal();
        wal = FileChannel.open(dir.resolve("wal.log"), CREATE, WRITE, APPEND);
    }

    public synchronized void put(String key, byte[] value) throws IOException { write(key, value); }

    public synchronized void delete(String key) throws IOException { write(key, null); }

    private void write(String key, byte[] value) throws IOException {
        wal.write(ByteBuffer.wrap(encode(key, value)));        // 1. append to the log
        if (syncEvery > 0 && ++unsynced >= syncEvery) {         // 2. make it durable (per policy)
            wal.force(false);
            unsynced = 0;
        }
        mem.put(key, new Entry(value));                         // 3. only then update memory
        memBytes += key.length() + (value == null ? 0 : value.length) + 16;
        if (memBytes >= memLimit) flush();
    }

    public synchronized byte[] get(String key) throws IOException {
        Entry e = mem.get(key);
        if (e != null) return e.value();
        for (int i = tables.size() - 1; i >= 0; i--) {          // newest table first
            SSTable t = tables.get(i);
            if (useBloom && !t.bloom.mightContain(key)) continue;   // definitely not in this file
            tableReads++;
            e = t.get(key);
            if (e != null) return e.value();                    // a tombstone returns null: deleted
        }
        return null;
    }

    /** Write the memtable as a new SSTable, then start a fresh WAL. */
    public synchronized void flush() throws IOException {
        if (mem.isEmpty()) return;
        tables.add(writeTable(mem));
        mem = new TreeMap<>();
        memBytes = 0;
        wal.close();                                            // the table is durable: the log can go
        Files.delete(dir.resolve("wal.log"));
        wal = FileChannel.open(dir.resolve("wal.log"), CREATE, WRITE, APPEND);
    }

    /** Merge every SSTable into one, keeping the newest value of each key and dropping tombstones. */
    public synchronized void compact() throws IOException {
        if (tables.size() < 2) return;
        TreeMap<String, Entry> merged = new TreeMap<>();
        for (SSTable t : tables) merged.putAll(t.readAll());   // oldest to newest: newer values win
        merged.values().removeIf(Entry::deleted);              // safe: no older table survives
        List<SSTable> old = List.copyOf(tables);
        tables.clear();
        tables.add(writeTable(merged));                        // the new table is durable first...
        for (SSTable t : old) {                                // ...then the old ones go
            t.channel.close();
            Files.delete(t.path);
        }
    }

    public synchronized int tableCount() { return tables.size(); }

    @Override
    public synchronized void close() throws IOException {
        wal.force(false);
        wal.close();
        for (SSTable t : tables) t.channel.close();
    }

    private SSTable writeTable(TreeMap<String, Entry> entries) throws IOException {
        Path tmp = dir.resolve("table.tmp");
        Path dest = dir.resolve("%06d.sst".formatted(nextTable++));
        try (FileChannel ch = FileChannel.open(tmp, CREATE, WRITE, TRUNCATE_EXISTING);
             var out = new BufferedOutputStream(Channels.newOutputStream(ch), 1 << 16)) {
            for (Map.Entry<String, Entry> e : entries.entrySet()) {
                out.write(encode(e.getKey(), e.getValue().value()));
            }
            out.flush();
            ch.force(true);                                    // the bytes are on disk...
        }
        Files.move(tmp, dest, ATOMIC_MOVE);                    // ...before the table gets its real name
        return SSTable.load(dest, useBloom);
    }

    private void replayWal() throws IOException {
        Path log = dir.resolve("wal.log");
        if (!Files.exists(log)) return;
        try (var in = new DataInputStream(new BufferedInputStream(Files.newInputStream(log)))) {
            Object[] rec;
            while ((rec = readRecord(in)) != null) {
                mem.put((String) rec[0], new Entry((byte[]) rec[1]));
            }
        }
    }

    // Record format: [int keyLength][int valueLength + 1][key bytes][value bytes]; valueLength + 1 == 0 is a tombstone.
    static byte[] encode(String key, byte[] value) {
        byte[] k = key.getBytes(UTF_8);
        int vlen = value == null ? 0 : value.length + 1;
        ByteBuffer b = ByteBuffer.allocate(8 + k.length + (value == null ? 0 : value.length));
        b.putInt(k.length).putInt(vlen).put(k);
        if (value != null) b.put(value);
        return b.array();
    }

    /** Returns {key, value} or null at a clean end of file or a torn (half-written) record. */
    static Object[] readRecord(DataInputStream in) throws IOException {
        int klen, vlen;
        try {
            klen = in.readInt();
            vlen = in.readInt();
        } catch (EOFException e) {
            return null;
        }
        if (klen < 0 || klen > (1 << 20) || vlen < 0 || vlen > (1 << 26)) return null;   // garbage: torn
        byte[] k = new byte[klen];
        byte[] v = vlen == 0 ? null : new byte[vlen - 1];
        try {
            in.readFully(k);
            if (v != null) in.readFully(v);
        } catch (EOFException e) {
            return null;                                                                 // torn tail
        }
        return new Object[]{new String(k, UTF_8), v};
    }

    private static int number(Path p) {
        String name = p.getFileName().toString();
        return Integer.parseInt(name.substring(0, name.indexOf('.')));
    }

    /** An immutable sorted file, with every 64th key kept in memory as a sparse index. */
    static final class SSTable {
        static final int INDEX_EVERY = 64;
        final Path path;
        final List<String> indexKeys = new ArrayList<>();
        final List<Long> indexOffsets = new ArrayList<>();
        final FileChannel channel;
        final long size;
        BloomFilter bloom;

        private SSTable(Path path) throws IOException {
            this.path = path;
            this.channel = FileChannel.open(path, READ);
            this.size = channel.size();
        }

        static SSTable load(Path path, boolean withBloom) throws IOException {
            SSTable t = new SSTable(path);
            List<String> keys = new ArrayList<>();
            try (var counting = new CountingInputStream(new BufferedInputStream(Files.newInputStream(path), 1 << 16));
                 var in = new DataInputStream(counting)) {
                long offset = 0;
                Object[] rec;
                while ((rec = readRecord(in)) != null) {
                    String key = (String) rec[0];
                    if (keys.size() % INDEX_EVERY == 0) {
                        t.indexKeys.add(key);
                        t.indexOffsets.add(offset);
                    }
                    keys.add(key);
                    offset = counting.count;
                }
            }
            if (withBloom) {
                t.bloom = new BloomFilter(keys.size());
                keys.forEach(t.bloom::add);
            }
            return t;
        }

        /** Binary-search the sparse index, then read and scan one block of at most 64 records. */
        Entry get(String key) throws IOException {
            int i = Collections.binarySearch(indexKeys, key);
            if (i < 0) i = -i - 2;                     // the block that starts at or before the key
            if (i < 0) return null;                    // smaller than the first key in the file
            long start = indexOffsets.get(i);
            long end = i + 1 < indexOffsets.size() ? indexOffsets.get(i + 1) : size;
            ByteBuffer block = ByteBuffer.allocate((int) (end - start));
            while (block.hasRemaining()) {
                if (channel.read(block, start + block.position()) < 0) break;   // positional read
            }
            var in = new DataInputStream(new java.io.ByteArrayInputStream(block.array()));
            Object[] rec;
            while ((rec = readRecord(in)) != null) {
                int cmp = ((String) rec[0]).compareTo(key);
                if (cmp == 0) return new Entry((byte[]) rec[1]);
                if (cmp > 0) return null;              // sorted: we've passed where it would be
            }
            return null;
        }

        TreeMap<String, Entry> readAll() throws IOException {
            TreeMap<String, Entry> all = new TreeMap<>();
            try (var in = new DataInputStream(new BufferedInputStream(Files.newInputStream(path), 1 << 16))) {
                Object[] rec;
                while ((rec = readRecord(in)) != null) all.put((String) rec[0], new Entry((byte[]) rec[1]));
            }
            return all;
        }
    }

    /** About 10 bits per key and 7 probes: roughly 1% false positives, never a false negative. */
    static final class BloomFilter {
        private final long[] bits;
        private final int size;

        BloomFilter(int expectedKeys) {
            size = Math.max(64, expectedKeys * 10);
            bits = new long[(size + 63) / 64];
        }

        void add(String key) {
            long h = hash(key);
            int h1 = (int) h, h2 = (int) (h >>> 32);
            for (int i = 0; i < 7; i++) {
                int bit = Math.floorMod(h1 + i * h2, size);
                bits[bit >>> 6] |= 1L << bit;
            }
        }

        boolean mightContain(String key) {
            long h = hash(key);
            int h1 = (int) h, h2 = (int) (h >>> 32);
            for (int i = 0; i < 7; i++) {
                int bit = Math.floorMod(h1 + i * h2, size);
                if ((bits[bit >>> 6] & (1L << bit)) == 0) return false;   // one zero bit: definitely absent
            }
            return true;                                                  // maybe present
        }

        private static long hash(String key) {   // 64-bit FNV-1a
            long h = 0xcbf29ce484222325L;
            for (byte b : key.getBytes(UTF_8)) {
                h ^= b;
                h *= 0x100000001b3L;
            }
            return h;
        }
    }

    /** Counts bytes read, so the SSTable loader knows each record's offset. */
    static final class CountingInputStream extends java.io.FilterInputStream {
        long count;
        CountingInputStream(InputStream in) { super(in); }
        @Override public int read() throws IOException {
            int b = super.read();
            if (b >= 0) count++;
            return b;
        }
        @Override public int read(byte[] buf, int off, int len) throws IOException {
            int n = super.read(buf, off, len);
            if (n > 0) count += n;
            return n;
        }
    }
}
```

A few details worth noticing:

- **Flush order:** write the new table, `force` it, rename it into place, and only then delete the WAL. If the machine dies anywhere in between, either the old WAL or the new table survives.
- **Compaction order:** the merged table is durable and renamed before any old table is deleted. Tombstones can be dropped only because this compaction merges *every* table; a compaction of a subset would have to keep them.
- **Torn records:** `readRecord` returns `null` on a short read or an absurd length, so recovery keeps everything before a half-written record and drops the fragment.
- **One lock:** every public method is `synchronized`. Real engines run reads in parallel with writes and compaction, using reference-counted files and a manifest of live tables.

## The crash test

A child process writes with `force` on every write and prints each key only **after** `put` returned. The parent reads those acknowledgements, kills the child with `SIGKILL` after 1.5 seconds, reopens the database, and checks every acknowledged key:

```java
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

public class CrashTest {
    public static void main(String[] args) throws Exception {
        if (args.length == 2) {                       // child: write forever, acknowledge each put
            writer(Path.of(args[0]), Integer.parseInt(args[1]));
            return;
        }
        int syncEvery = args.length > 0 ? Integer.parseInt(args[0]) : 1;
        Path dir = Files.createTempDirectory("lsm-crash");
        String java = ProcessHandle.current().info().command().orElse("java");
        Process child = new ProcessBuilder(java, "-cp", System.getProperty("java.class.path"),
                "CrashTest", dir.toString(), String.valueOf(syncEvery)).start();

        List<String> acked = new ArrayList<>();
        long deadline = System.currentTimeMillis() + 1500;
        try (var out = new BufferedReader(new InputStreamReader(child.getInputStream()))) {
            String line;
            while ((line = out.readLine()) != null) {
                acked.add(line);
                if (System.currentTimeMillis() > deadline) {
                    child.destroyForcibly();          // SIGKILL: no shutdown hooks, no close()
                    break;
                }
            }
        }
        child.waitFor();

        int missing = 0;
        try (Lsm db = new Lsm(dir, syncEvery, true, 64 * 1024)) {
            for (String key : acked) {
                if (db.get(key) == null) missing++;
            }
        }
        System.out.printf("force every %d write(s): killed after %,d acknowledged writes; missing after reopen: %d%n",
                syncEvery, acked.size(), missing);
    }

    static void writer(Path dir, int syncEvery) throws IOException {
        try (Lsm db = new Lsm(dir, syncEvery, true, 64 * 1024)) {   // small memtable: flushes happen too
            for (int i = 0; ; i++) {
                String key = "payment:" + i;
                db.put(key, ("{\"amount\":" + i + "}").getBytes());
                System.out.println(key);              // acknowledge only after put returned
                System.out.flush();
            }
        }
    }
}
```

```bash
javac -d out Lsm.java CrashTest.java
java -cp out CrashTest 1     # force every write
java -cp out CrashTest 0     # never force
```

Three runs of each on a laptop (how many writes fit in 1.5 seconds depends on your disk and machine):

```
force every 1 write(s): killed after 266 acknowledged writes; missing after reopen: 0
force every 1 write(s): killed after 288 acknowledged writes; missing after reopen: 0
force every 1 write(s): killed after 297 acknowledged writes; missing after reopen: 0
force every 0 write(s): killed after 131,048 acknowledged writes; missing after reopen: 0
force every 0 write(s): killed after 87,888 acknowledged writes; missing after reopen: 0
force every 0 write(s): killed after 126,093 acknowledged writes; missing after reopen: 0
```

**Both policies lost nothing.** That's the correct result, and a trap. `SIGKILL` kills the *process*, but bytes it already passed to `write` sit in the operating system's page cache, which outlives the process. `force` protects against **power loss or a kernel crash**, where the page cache itself disappears, and a process kill can't simulate that.

So this test proves the recovery code (WAL replay, torn-record handling, flush ordering) but says nothing about the `force` policy. Proving that needs a power cut, a virtual machine you can hard-reset, or a fault-injection tool that drops unsynced writes ([fault injection](info:fault-injection) covers the idea). Write that limitation down next to your results.

## What goes wrong

- **Forgetting to `force` the new SSTable before deleting the WAL.** A power cut then loses both.
- **Deleting old tables before the merged one is durable.**
- **Dropping tombstones in a partial compaction,** which resurrects deleted keys from older tables.
- **Reusing a buffered stream after a seek,** which reads stale buffered bytes. Positional reads avoid the problem.
- **Mixing key orderings:** `String.compareTo` compares UTF-16 code units, which can differ from the byte order of UTF-8 for characters outside the Basic Multilingual Plane. Use one ordering everywhere.

## Summary

- An LSM engine is a WAL, a sorted memtable, immutable SSTables with a sparse index and a Bloom filter, and compaction.
- The write order is log, force (per policy), memory. Flush and compaction always make the new file durable before deleting the old one.
- Recovery loads the SSTables, replays the WAL, and drops a torn last record.
- A `kill -9` test proves recovery code, not durability against power loss.
