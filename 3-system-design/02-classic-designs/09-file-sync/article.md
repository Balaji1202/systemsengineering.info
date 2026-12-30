deep: true

---

# File storage and sync

This is a deep dive: it applies the design method to a Dropbox-like product, building on the sync cursors from [Chat](info:chat). You can skip it and continue with [A metrics and logging pipeline](info:metrics-pipeline).

Uploading a file looks simple: drag it in, watch a progress bar, retry if the connection drops. A file-sync product does that at scale, with three hard questions behind it. How do you store petabytes durably? How do you move multi-gigabyte files over bad networks without starting over? And how do you keep many devices in sync without re-sending a whole file when one byte changes?

## Requirements

**Functional:**

- Upload and download files up to several GB, organized in folders.
- Sync changes across all of a user's devices, including edits made offline.
- Share folders with other users, with permissions.
- Keep version history; restore a deleted file or an older version.

**Non-functional:**

- **Durability above everything:** a file that was confirmed as uploaded must never be lost. Object stores advertise eleven nines (99.999999999%) of designed durability per object per year, by replicating or erasure-coding across zones.
- **Bandwidth efficiency:** send only what changed.
- **Consistent metadata:** a file is never shown in two places after a move, and two devices never silently overwrite each other.
- Encrypted in transit and at rest, access-controlled on every file.
- Cost: storage dominates the bill.

**Out of scope:** real-time collaborative editing of documents (that's operational transformation or CRDTs, a different design), full-text search of contents.

## Estimates

Assume 50 million users, 2 GB stored on average, 10 million of them uploading 50 MB a day, and 1,000 files per user:

| Quantity | Estimate |
|---|---|
| File data | 50M × 2 GB = **100 PB** |
| Upload ingest | 10M × 50 MB = 500 TB/day ≈ **5.8 GB/s** average |
| File records | 50M × 1,000 = **50 billion** |
| Metadata | 50 billion × 300 B ≈ **15 TB** |

The conclusion splits the design in two. **Data** is enormous, immutable once written, and needs only "put this blob, get this blob": an **object store** (S3 or similar). **Metadata** is small in comparison but mutable, queried in many ways (list a folder, find versions, check permissions) and must be strongly consistent: a **sharded transactional database**. Keeping the two apart, and never streaming file bytes through the metadata service, is the central idea.

## API

```text
POST /v1/files/{namespace}/check        {"chunks": ["sha256:9f86...", "sha256:1b4f...", ...]}
  -> 200 {"missing": ["sha256:1b4f..."], "upload_urls": {"sha256:1b4f...": "https://store/...&sig=..."}}

PUT  <signed upload URL>                (the chunk bytes, straight to the object store)

POST /v1/files/{namespace}/commit       {"path": "/reports/q4.pdf", "chunks": [...], "base_version": 41}
  -> 200 {"version": 42}
  -> 409 {"error": "conflict", "current_version": 43}

GET  /v1/changes/{namespace}?cursor=1873442&wait=60    (long poll)
  -> 200 {"changes": [...], "cursor": 1873460}
```

Uploading is two steps: ask which chunks the server lacks, upload only those directly to storage with short-lived signed URLs, then **commit** the new file version in the metadata service. `base_version` is the version the device started editing from; it's how conflicts are detected.

## The core decision: chunks named by their content

Split each file into **chunks** of a few megabytes and name each chunk by the SHA-256 hash of its bytes. A file version is then a **manifest**: an ordered list of chunk hashes. This is **content-addressed storage**, the same idea container images use for their layers ([Container images](info:container-images)).

It buys four things at once:

- **Resumable uploads.** Chunks upload independently and in parallel. A dropped connection costs one chunk's progress, not the whole file. The manifest is committed only when every chunk exists.
- **Deduplication.** Before uploading, the client asks which hashes the server already has. A file copied to a second folder uploads nothing.
- **Delta sync.** Edit a few bytes and only the chunks containing the edit are new.
- **Integrity.** The name *is* the checksum: a downloaded chunk whose hash doesn't match is corrupt.

The catch is in the third point: it depends on **where chunk boundaries fall**. With fixed-size chunks, inserting a few bytes near the start shifts every later byte, so every later chunk changes. **Content-defined chunking** places boundaries where a rolling hash of the last few dozen bytes matches a pattern, so boundaries move *with* the content: after an insertion, the boundaries resynchronize right after the edit. Here are both, on a 100 MiB file with 10 bytes inserted near the start:

```java
import java.security.MessageDigest;
import java.util.*;

public class Chunking {
    static final int MIN = 256 * 1024, MAX = 4 * 1024 * 1024;
    static final long MASK = (1L << 20) - 1;          // a boundary every ~1 MiB on average
    static final long[] GEAR = new long[256];
    static {
        var rnd = new Random(7);
        for (int i = 0; i < 256; i++) GEAR[i] = rnd.nextLong();
    }

    // Fixed-size chunks: a boundary every 1 MiB, whatever the bytes are.
    static List<int[]> fixed(byte[] data) {
        var chunks = new ArrayList<int[]>();
        for (int start = 0; start < data.length; start += 1 << 20) {
            chunks.add(new int[] {start, Math.min(data.length, start + (1 << 20))});
        }
        return chunks;
    }

    // Content-defined chunks: a rolling "gear" hash of the last bytes decides the boundary.
    static List<int[]> contentDefined(byte[] data) {
        var chunks = new ArrayList<int[]>();
        int start = 0;
        long hash = 0;
        for (int i = 0; i < data.length; i++) {
            hash = (hash << 1) + GEAR[data[i] & 0xff];
            int len = i - start + 1;
            if ((len >= MIN && (hash & MASK) == 0) || len >= MAX) {
                chunks.add(new int[] {start, i + 1});
                start = i + 1;
                hash = 0;
            }
        }
        if (start < data.length) chunks.add(new int[] {start, data.length});
        return chunks;
    }

    static Set<String> hashes(byte[] data, List<int[]> chunks) throws Exception {
        var out = new HashSet<String>();
        for (int[] c : chunks) {
            var sha = MessageDigest.getInstance("SHA-256");
            sha.update(data, c[0], c[1] - c[0]);
            out.add(HexFormat.of().formatHex(sha.digest()));
        }
        return out;
    }

    static void compare(String name, byte[] before, byte[] after,
                        java.util.function.Function<byte[], List<int[]>> chunker) throws Exception {
        Set<String> old = hashes(before, chunker.apply(before));
        List<int[]> newChunks = chunker.apply(after);
        Set<String> now = hashes(after, newChunks);
        long toUpload = now.stream().filter(h -> !old.contains(h)).count();
        System.out.printf("%-16s %3d chunks, %3d must be uploaded after the edit%n",
                name, newChunks.size(), toUpload);
    }

    public static void main(String[] args) throws Exception {
        byte[] before = new byte[100 * 1024 * 1024];      // a 100 MiB file
        new Random(1).nextBytes(before);

        byte[] after = new byte[before.length + 10];      // insert 10 bytes at offset 1,000
        System.arraycopy(before, 0, after, 0, 1000);
        System.arraycopy("NEW BYTES!".getBytes(), 0, after, 1000, 10);
        System.arraycopy(before, 1000, after, 1010, before.length - 1000);

        compare("fixed 1 MiB", before, after, Chunking::fixed);
        compare("content-defined", before, after, Chunking::contentDefined);
    }
}
```

```
fixed 1 MiB      101 chunks, 101 must be uploaded after the edit
content-defined   72 chunks,   1 must be uploaded after the edit
```

A 10-byte insertion made **every** fixed-size chunk new: the whole 100 MiB goes up again. With content-defined chunking, only the chunk containing the edit changed. The hash shifts left one bit per byte, so a boundary depends only on the last 64 bytes; the minimum and maximum sizes stop pathological inputs from producing tiny or huge chunks. Tools such as rsync and restic, and FastCDC-style chunkers, work on the same principle.

```smart header="Pick the chunk size from the trade-off"
Small chunks mean finer deltas and better deduplication, but more requests, more manifest entries and more metadata rows. Large chunks mean fewer of all of those, but more bytes re-sent per edit and more progress lost per dropped connection. A few MiB on average is a common middle.
```

## Data model

Metadata lives in a sharded transactional database, sharded by **namespace** (a user's own files, or one shared folder), so that everything one commit touches lives on one shard ([Partitioning](info:partitioning)):

```sql
CREATE TABLE files (
    namespace_id  bigint NOT NULL,
    file_id       bigint NOT NULL,
    path          text NOT NULL,
    version       bigint NOT NULL,          -- current version, for optimistic concurrency
    deleted_at    timestamptz,
    PRIMARY KEY (namespace_id, file_id),
    UNIQUE (namespace_id, path)
);

CREATE TABLE file_versions (
    namespace_id  bigint NOT NULL,
    file_id       bigint NOT NULL,
    version       bigint NOT NULL,
    size_bytes    bigint NOT NULL,
    chunk_hashes  text[] NOT NULL,          -- the manifest
    created_by    bigint NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (namespace_id, file_id, version)
);

CREATE TABLE changes (                       -- the per-namespace change log devices sync from
    namespace_id  bigint NOT NULL,
    seq           bigint NOT NULL,
    file_id       bigint NOT NULL,
    kind          text NOT NULL,             -- 'put', 'move', 'delete'
    PRIMARY KEY (namespace_id, seq)
);

CREATE TABLE chunk_refs (                    -- for garbage collection
    chunk_hash    text PRIMARY KEY,
    ref_count     bigint NOT NULL,
    zero_since    timestamptz
);
```

A commit is one transaction: insert the new `file_versions` row, update `files` with `WHERE version = :base_version` (optimistic concurrency, as in [Optimistic locking](https://balaji1202.github.io/java.info/optimistic-locking.html)), append to `changes`, and adjust `chunk_refs`. If the update matches no row, someone else committed first: return `409`.

Chunk bytes live in the object store under their hash. Nothing in the object store is ever modified.

## Architecture

![File sync architecture](file-sync-architecture.svg)

**Upload (device A):** chunk the file, hash the chunks, ask the metadata service which are missing, `PUT` those directly to the object store with signed URLs, then commit the manifest. The signed URLs are scoped to one chunk and expire in minutes, the least-privilege idea from [IAM](info:iam). The metadata service never carries file bytes, so it stays small and fast while the object store absorbs 5.8 GB/s.

**Sync (device B):** each device keeps a **cursor** per namespace: the last `seq` of the change log it has applied, exactly like the per-conversation sequence in [Chat](info:chat). It long-polls (or holds a WebSocket) on the change notifier for "anything after my cursor?". When woken, it lists the changes since its cursor from the metadata service, downloads only the chunks it doesn't already have, assembles the files, and advances the cursor. A device that was offline for a week does the same thing, just with a longer list.

## Deep dives

**Conflicts.** Two devices edit the same file offline, then both commit with `base_version: 41`. The first wins and becomes version 42. The second gets `409`. Don't pick a winner by timestamp: last-write-wins with device clocks silently throws away someone's work ([Clocks](info:clocks)). The standard policy is **keep both**: commit the losing edit as a new file, "q4 (Maya's conflicted copy 2026-12-30).pdf", and let the human merge. Automatic merging is only safe for formats designed for it.

**Durability: replication or erasure coding.** Three full copies across zones cost 3× the storage. **Erasure coding** splits each object into data fragments plus parity fragments: with 10 data + 4 parity, any 10 of the 14 fragments rebuild the object, so it survives losing 4, at 1.4× the storage. At 100 PB, the difference between 3× and 1.4× is 160 PB of disks. The cost is CPU, and slower, more complex repair. Background **scrubbing** reads everything periodically and repairs fragments that rotted silently. A managed object store does this for you, which is a large part of why you'd use one ([Managed services and cost](info:managed-services-cost)).

**Garbage collection: the dangerous part.** A chunk may be deleted only when no version anywhere references it. Bugs here lose data permanently, so make deletion slow and reversible:

- Maintain `ref_count` in the same transaction as each commit and version expiry.
- When a count reaches zero, record `zero_since`, and don't delete yet.
- After a grace period (say 30 days), a collector re-verifies the count is still zero (a newly committed version may have referenced the same chunk again, thanks to deduplication), then moves the chunk to a "trash" bucket, and only later deletes it.
- Periodically, reconcile: compute references from the manifests from scratch and compare with `ref_count`.

**Deduplication across users leaks information.** If uploading a file uploads nothing because "the server already has these chunks", a user can test whether *anyone* has stored a given file (a leaked document, say). Deduplicate only within a namespace or account, or accept the leak knowingly.

**Encryption.** Encrypt at rest with keys from a key management service ([Secrets management](info:secrets-management)). Client-side, end-to-end encryption hides contents from the service entirely, but disables server-side deduplication across users, previews and search.

**Hot and cold data.** Most files are rarely read after a month. Move their chunks to a colder, cheaper storage class, accounting for retrieval latency and fees. Popular shared files go behind a CDN; range requests let clients resume downloads and fetch parts.

**Deletion and legal holds.** "Delete" moves a file to trash for 30 days. A true deletion request must remove every version and, after the retention period, the backups; a legal hold must block exactly that.

## Failure modes

| Failure | Effect | Mitigation |
|---|---|---|
| Upload interrupted | Partial file | Resume per chunk; the manifest commits only when all chunks exist |
| Chunks uploaded, commit fails | Orphan chunks | Never referenced, so GC collects them after the grace period |
| Two devices edit offline | Conflicting versions | Optimistic version check; keep both as a conflicted copy |
| Zone of the object store lost | Fragments missing | Replication or erasure coding across zones; repair restores redundancy |
| GC bug deletes a live chunk | Permanent data loss | Grace period, re-verification, trash bucket, periodic reference reconciliation |
| Notifier down | Devices sync late | Devices also poll the change log every few minutes |
| Corrupted chunk | Bad file | Verify the hash on download; fetch another replica; scrubbing |

## Trade-offs

- **Chunk size:** delta efficiency and dedupe vs. request and metadata overhead.
- **Content-defined vs. fixed chunking:** CPU per byte vs. re-uploading everything after an insertion.
- **Erasure coding vs. replication:** 1.4× vs. 3× storage, against repair complexity and CPU.
- **Cross-user deduplication vs. privacy.**
- **Keep both vs. automatic merge:** never losing work vs. a cleaner folder.
- **Strong metadata consistency vs. latency:** commits go to one shard's primary, wherever the user is.

## In the interview

**The first five minutes.** Clarify: file sizes, number of devices, sharing, version history. Estimate: about 100 PB of data, 15 TB of metadata, 6 GB/s of uploads. Say the conclusion: "data and metadata have completely different shapes, so I'll put file bytes in an object store, uploaded directly by clients, and keep metadata in a sharded transactional database; files are lists of content-hashed chunks."

**A 45-minute plan.** In minutes: requirements and the data-versus-metadata numbers (0 to 6); API (6 to 10); chunks, manifests and deduplication, the core decision (10 to 18); the metadata model and the upload and sync paths on the drawing (18 to 26); deep dives on conflicts, garbage collection and durability (26 to 38); failure modes and trade-offs (38 to 43); questions (43 to 45).

**Three deep dives to expect:**

1. One byte changes in a 1 GB file: what's uploaded? (Chunking, content-defined boundaries, the `check` call.)
2. Two devices edit the same file offline: what happens? (Base version, `409`, conflicted copy, no last-write-wins.)
3. How do you delete data safely with deduplication? (Reference counts, grace period, re-verification.)

**Trade-offs to name:** chunk size, erasure coding vs. replication, cross-user dedupe vs. privacy.

**Common mistakes:**

- Streaming file bytes through the API servers.
- Storing files as blobs in the metadata database.
- Fixed-size chunks with a claim of efficient delta sync.
- Last-write-wins by timestamp for conflicts.
- Deleting chunks as soon as a file is deleted.

## Summary

- Separate data (huge, immutable, in an object store, uploaded directly with signed URLs) from metadata (small, mutable, strongly consistent, sharded by namespace).
- Files are manifests of content-hashed chunks: resumable uploads, deduplication, delta sync and integrity checks come with it.
- Content-defined chunking keeps chunk boundaries stable under insertions; fixed-size chunking re-uploads everything after the edit.
- Devices sync from a per-namespace change log with a cursor; conflicts are detected by version and resolved by keeping both.
- Garbage collection of shared chunks is where data gets lost: reference counts, a grace period and re-verification.
