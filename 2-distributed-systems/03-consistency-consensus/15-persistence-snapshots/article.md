deep: true

---

# Persistence and snapshots

This is a deep dive: it covers what the simulated [Raft key-value store](info:raft-kv-store) leaves out, namely durable state on a real disk, log compaction, and changing the members of a cluster. You can skip it and continue with [the log abstraction](info:log-abstraction).

Any program that must survive a crash has to decide when to write to disk, and "I'll save it later" means "I'll lose it when the process dies". A Raft node faces a strict version of this: some state must be on disk **before the node answers anyone**, or a crash can make it break its own promises.

## What must survive, and when

Three things, as [the Raft overview](info:raft) said:

1. `currentTerm`, the latest term the node has seen;
2. `votedFor`, whom it voted for in that term;
3. the log.

Everything else is rebuilt after a restart: the commit index is relearned from the leader, and the state machine is rebuilt by replaying the log (or by loading a snapshot, below). In our simulation, "persistent" simply meant "fields that `restart()` doesn't reset": a disk that never fails.

The rule is **persist before you respond**. A node writes and flushes these values before it replies to `RequestVote` (it has voted) or `AppendEntries` (it has stored entries), and a leader flushes a new entry before counting itself toward the majority.

## The forgotten vote

Here's what goes wrong if `votedFor` isn't saved. In a three-node cluster, B asks A for its vote in term 1, and A grants it. A crashes before B's first heartbeat reaches it, and restarts. Then C, which was cut off and is also in term 1, asks A. The test drives exactly that sequence, with timers turned off so elections happen only when the test says so:

```java
/** A node votes, restarts, and votes again in the same term. */
public class ForgottenVote {
    public static void main(String[] args) {
        System.out.println("votedFor persisted:");
        run(false);
        System.out.println("votedFor forgotten on restart:");
        run(true);
    }

    static void run(boolean bug) {
        Bugs.FORGET_VOTE_ON_RESTART = bug;
        Cluster c = new Cluster(3, 1);
        for (Node node : c.nodes) {
            node.electionMin = node.electionMax = 1_000_000;    // we start elections by hand
            node.resetElectionTimer();
        }
        Node a = c.nodes[0], b = c.nodes[1], cc = c.nodes[2];

        c.net.partition(new int[]{0, 1}, new int[]{2});
        b.startElection();                                       // B asks A, term 1
        c.sim.runUntil(() -> b.role == Role.LEADER, 20);
        System.out.println("  B is " + b.role + " in term " + b.currentTerm + "; A voted for " + a.votedFor);

        a.crash();                                               // before B's first AppendEntries lands
        c.sim.runFor(10);
        a.restart();
        System.out.println("  A restarted: term " + a.currentTerm + ", votedFor " + a.votedFor);

        c.net.partition(new int[]{0, 2}, new int[]{1});
        cc.startElection();                                      // C asks A, also term 1
        c.sim.runFor(20);
        System.out.println("  C is " + cc.role + " in term " + cc.currentTerm
                + "; violations: " + c.observer.violations);
        Bugs.reset();
    }
}
```

Nodes are numbered from 0, so A is node 0, B is node 1, and C is node 2:

```
votedFor persisted:
  B is LEADER in term 1; A voted for 1
  A restarted: term 1, votedFor 1
  C is CANDIDATE in term 1; violations: []
votedFor forgotten on restart:
  B is LEADER in term 1; A voted for 1
  A restarted: term 1, votedFor -1
  C is LEADER in term 1; violations: [ELECTION SAFETY: term 1 has two leaders (1 and 2)]
```

With the vote remembered, A refuses C, and C stays a candidate until it tries again in a later term. With the vote forgotten, A votes twice in term 1, and B and C each have a majority that includes A: **two leaders in one term**. From there, each can commit different entries at the same index.

The random chaos campaigns in [fault injection](info:fault-injection) ran this bug for 2,000 seeds without ever seeing it. It needs a restart inside a window of a few milliseconds, during one particular election. That's why persistence has to be reasoned about from the protocol, and tested with constructed scenarios, not left to chaos to find.

## Why entries must be flushed before acknowledging

A follower replies "success" to `AppendEntries`. The leader counts it toward the majority and tells the client "committed". If the follower hadn't flushed the entry and loses power, the entry is now on fewer nodes than the leader believes. With bad luck (two such followers, in a five-node cluster), a committed entry exists only on a minority, and the next election can elect a leader without it. An acknowledged write disappears.

## A durable log in Java

Here's the persistence layer a real node needs: an append-only log file and a small metadata file for the term and vote. It uses the techniques from [crash safety](info:crash-safety): records with a length and a checksum, and an atomic rename for the metadata.

```java
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.ArrayList;
import java.util.List;
import java.util.zip.CRC32C;

import static java.nio.file.StandardOpenOption.*;

/** Raft's persistent state on disk: an append-only log file and a small metadata file. */
public class DurableLog implements AutoCloseable {
    record Entry(int term, String cmd) {}

    private final Path dir;
    private final FileChannel log;

    DurableLog(Path dir) throws IOException {
        this.dir = dir;
        Files.createDirectories(dir);
        this.log = FileChannel.open(dir.resolve("log"), CREATE, WRITE, APPEND);
    }

    /** Record layout: [length][crc][term][command bytes]. Nothing is durable until sync(). */
    void append(Entry e) throws IOException {
        byte[] cmd = e.cmd().getBytes(StandardCharsets.UTF_8);
        ByteBuffer body = ByteBuffer.allocate(4 + cmd.length).putInt(e.term()).put(cmd).flip();
        CRC32C crc = new CRC32C();
        crc.update(body.duplicate());
        ByteBuffer record = ByteBuffer.allocate(8 + body.remaining())
                .putInt(body.remaining()).putInt((int) crc.getValue()).put(body).flip();
        while (record.hasRemaining()) log.write(record);
    }

    /** fsync: returns only when the appended records are on stable storage. */
    void sync() throws IOException {
        log.force(false);
    }

    /** currentTerm and votedFor: write a new file, fsync it, then atomically rename it over the old one. */
    void saveMeta(int currentTerm, int votedFor) throws IOException {
        Path tmp = dir.resolve("meta.tmp");
        try (FileChannel ch = FileChannel.open(tmp, CREATE, WRITE, TRUNCATE_EXISTING)) {
            ch.write(ByteBuffer.allocate(8).putInt(currentTerm).putInt(votedFor).flip());
            ch.force(true);
        }
        Files.move(tmp, dir.resolve("meta"), StandardCopyOption.ATOMIC_MOVE);
    }

    /** Reads records until the end or the first damaged one, and cuts the file there. */
    static List<Entry> recover(Path dir) throws IOException {
        List<Entry> entries = new ArrayList<>();
        try (FileChannel ch = FileChannel.open(dir.resolve("log"), READ, WRITE)) {
            ByteBuffer all = ByteBuffer.allocate((int) ch.size());
            while (all.hasRemaining() && ch.read(all) >= 0) { }
            all.flip();
            int good = 0;
            while (all.remaining() >= 8) {
                int length = all.getInt();
                int crc = all.getInt();
                if (length < 4 || length > all.remaining()) break;       // torn: the record isn't all there
                ByteBuffer body = all.slice(all.position(), length);
                CRC32C check = new CRC32C();
                check.update(body.duplicate());
                if ((int) check.getValue() != crc) break;                // damaged: stop here
                byte[] cmd = new byte[length - 4];
                int term = body.getInt();
                body.get(cmd);
                entries.add(new Entry(term, new String(cmd, StandardCharsets.UTF_8)));
                all.position(all.position() + length);
                good = all.position();
            }
            ch.truncate(good);                                           // drop the bad tail
            ch.force(true);
        }
        return entries;
    }

    @Override
    public void close() throws IOException {
        log.close();
    }

    public static void main(String[] args) throws IOException {
        Path dir = Files.createTempDirectory("raft-node");

        // 1. Write 1,000 entries, one fsync per batch of 100.
        try (DurableLog d = new DurableLog(dir)) {
            d.saveMeta(7, 2);
            for (int i = 1; i <= 1000; i++) {
                d.append(new Entry(7, "set order:" + i + " paid"));
                if (i % 100 == 0) d.sync();
            }
        }
        long size = Files.size(dir.resolve("log"));
        System.out.println("wrote 1000 entries, " + size + " bytes");

        // 2. A crash in the middle of the last record: cut the file 5 bytes short.
        try (FileChannel ch = FileChannel.open(dir.resolve("log"), WRITE)) {
            ch.truncate(size - 5);
        }
        List<Entry> recovered = recover(dir);
        System.out.println("after a torn write: " + recovered.size() + " entries, last = " + recovered.getLast());

        // 3. One flipped byte in the middle: that record and everything after it are discarded.
        try (FileChannel ch = FileChannel.open(dir.resolve("log"), READ, WRITE)) {
            ch.write(ByteBuffer.wrap(new byte[]{'X'}), ch.size() / 2);
        }
        System.out.println("after a corrupted byte: " + recover(dir).size() + " entries");

        // 4. The cost of fsync: 2,000 appends, synced after each one or after every 100.
        for (int batch : new int[]{1, 100}) {
            try (DurableLog d = new DurableLog(Files.createTempDirectory("raft-bench"))) {
                long start = System.nanoTime();
                for (int i = 1; i <= 2000; i++) {
                    d.append(new Entry(1, "set k" + i + " v"));
                    if (i % batch == 0) d.sync();
                }
                double secs = (System.nanoTime() - start) / 1e9;
                System.out.printf("fsync every %3d entries: %,.0f entries/s%n", batch, 2000 / secs);
            }
        }
    }
}
```

The parts that matter:

- **`force` is the `fsync`.** `FileChannel.write` hands bytes to the operating system's page cache; only `force` asks the operating system to push them to the device and waits. How far that push goes depends on the platform: on macOS, a plain `fsync` doesn't flush the drive's own write cache (that takes `F_FULLFSYNC`), so check what your JDK and OS do before you trust a benchmark. `force(false)` skips flushing file metadata such as the modification time, which the log doesn't need.
- **Every record has a length and a CRC-32C checksum.** A crash can leave half a record at the end of the file (a **torn write**), or a disk can return a damaged block. Recovery reads records until one is incomplete or fails its checksum, and truncates the file there.
- **The metadata is replaced atomically:** write a temporary file, flush it, then `Files.move` with `ATOMIC_MOVE`. After a crash, `meta` is either the old version or the new one, never half of each. On Linux, flushing the directory afterwards also makes the rename itself durable; not every platform lets Java open a directory for that.

Run it with `java DurableLog.java`. On a laptop (Apple M5, macOS, built-in SSD), a typical run (the last two numbers vary from run to run; another run gave 282 and 24,534):

```
wrote 1000 entries, 29893 bytes
after a torn write: 999 entries, last = Entry[term=7, cmd=set order:999 paid]
after a corrupted byte: 501 entries
fsync every   1 entries: 219 entries/s
fsync every 100 entries: 18,567 entries/s
```

Recovery dropped exactly the torn record, and after a flipped byte in the middle of the file, it kept the 501 records before the damage and discarded the rest. Discarding is the right response for a Raft node: entries it lost will be sent again by the leader, just as for a follower that was simply behind. (A node must never silently lose entries it already **acknowledged**, though; a corrupted log on a voter is a reason to rebuild that node from the others, not to keep voting.)

The timing is the important number. Flushing after every entry managed a few hundred entries per second here; flushing once per 100 entries, around twenty thousand. That's a factor of about 80, and it varies enormously between disks, operating systems and cloud volumes, so measure on yours. Every Raft write waits for a flush on a majority, so production systems:

- **batch** (group commit): one flush covers every entry that arrived meanwhile;
- **pipeline:** send the next `AppendEntries` before the previous reply has arrived;
- use **fast storage**, and a separate device for the log so its sequential writes don't compete with other I/O.

Not flushing at all makes writes fast and the guarantee false, the same trade-off as PostgreSQL's `synchronous_commit = off`.

```warn header="Disks that lie"
Some disks and virtual machines acknowledge a flush that only reached a volatile write cache. The checksums let you detect damage after the fact; they can't bring back an acknowledged write. Test your storage by cutting power (or killing the VM) under write load, and check what's left.
```

## Snapshots

The log grows forever, and a node that restarts must replay all of it. The fix is a **snapshot**: each node periodically saves its state machine's state, together with the index and term of the last entry the snapshot includes, and discards the log up to there.

![The log before and after a snapshot at index 5000](persistence-snapshots-snapshot.svg)

- Each node snapshots **independently**, when its log passes a size threshold. A snapshot contains only committed, applied entries, so it never includes anything that could later be replaced.
- The snapshot's "last included index and term" take the place of the discarded entries in the consistency check: the first entry after the snapshot has them as its `prevLogIndex` and `prevLogTerm`.
- A follower so far behind that the leader has already discarded the entries it needs gets the snapshot itself, through a third RPC, **`InstallSnapshot`**, and continues from there. This is also how a brand-new node catches up quickly.
- Snapshotting a large state machine takes time. Real systems do it in the background, with copy-on-write data structures or a fork of the process, so the node keeps serving. Snapshot files are written and verified as carefully as the log.

## Membership changes

The members of a cluster change: a failed machine is replaced, a cluster grows from three nodes to five. Each node must know the configuration, because it decides what a majority is. Changing it is dangerous, because nodes learn about the change at different moments.

Suppose we tell three nodes {A, B, C} that the cluster is now {A, B, C, D, E}. For a moment:

- A and B still use the old configuration, where a majority is 2 of 3;
- C, D and E already use the new one, where a majority is 3 of 5.

A and B can elect a leader between them, and C, D and E can elect a different one. Two disjoint majorities, two leaders in one term: split brain, caused by nothing but reconfiguration.

![Changing from three to five nodes at once allows two disjoint majorities](persistence-snapshots-membership.svg)

There are two safe ways out, both described by Raft's authors:

- **Joint consensus** (the paper, section 6): the cluster passes through a transitional configuration in which every decision needs a majority of the old configuration **and** a majority of the new one. Only once that joint configuration is committed does the cluster switch to the new one alone.
- **One server at a time** (Ongaro's thesis, and the method most implementations use): add or remove a single node per step. Any majority of the old configuration and any majority of the new one then share a node, so two leaders can't be elected. Three to five becomes three to four, then four to five. The configuration is itself a log entry, and a node uses a new configuration as soon as it **appends** it, not when it's committed.

The one-at-a-time method had a subtle bug of its own, which Ongaro reported in 2015 on the raft-dev mailing list: across a leader change, two concurrent single-server changes could still produce disjoint majorities. The fix is that a new leader must commit an entry in its own term (its no-op) before it starts a configuration change. Even an algorithm designed for understandability, with a published proof, had a hole that took years to find.

Practical rules that follow:

- **New nodes join as non-voting learners** first, catch up through snapshots and the log, and become voters only when current. An empty voter counts toward the majority while holding no data, which can stall commits.
- **Removing the leader:** it replicates the new configuration without itself, then steps down once that's committed.
- **Removed servers can disrupt:** a removed node that doesn't know it was removed times out and starts elections with ever-higher terms. Pre-vote and "ignore vote requests while you've heard from a leader recently" stop it.
- **Reconfigure deliberately,** one step at a time, with the cluster healthy, and rehearse it before the day a machine actually dies.

## Summary

- `currentTerm`, `votedFor` and the log must be flushed to disk before a node replies; everything else is rebuilt.
- Forgetting the vote allows two leaders in one term; a constructed test shows it at once, while 2,000 random chaos runs never did.
- Log records need a length and checksum so recovery can drop a torn tail; metadata is replaced atomically with a rename.
- `fsync` dominates write latency (a few hundred versus around twenty thousand entries per second on one laptop, flushing each entry versus each 100), so real systems batch and pipeline.
- Snapshots bound the log; followers too far behind get the snapshot through `InstallSnapshot`.
- Change membership one server at a time, or through joint consensus, so old and new majorities always overlap; add new nodes as learners first.
