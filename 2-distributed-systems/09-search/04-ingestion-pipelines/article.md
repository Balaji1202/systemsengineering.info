# Ingestion pipelines

A search index is only as good as what's in it. Somewhere, a process reads documents from their source (a wiki, a ticket system, a folder of PDFs, a database table), cuts them into chunks, computes an embedding for each chunk, and writes them into the tables from [Vector indexes](info:vector-indexes) and [Full-text search](info:full-text-search). That process is the ingestion pipeline.

The first version is usually a script that re-reads everything and rebuilds the index every night. It works until the corpus grows, the embedding bill arrives, a deleted document keeps showing up in search, or two runs overlap and one crashes with a duplicate key. This article builds a pipeline that is idempotent (running it twice is the same as running it once), incremental (it does work only for what changed), and safe to run while people are searching.

How to cut documents into good chunks for retrieval quality is covered in [Chunking](https://balaji1202.github.io/aiengineering.info/chunking.html) on aiengineering.info. Here we care about a different property of a chunker: what one small edit costs.

## The stages

![The stages of an ingestion pipeline, with the content-hash check that skips unchanged work](ingestion-pipelines-stages.svg)

Every stage after "fetch" can be skipped if its input hasn't changed, and that is where the savings come from. Embedding is the expensive step: a network call to a model API, billed per token, rate-limited, and sometimes failing. The pipeline's main job is to call it as rarely as possible.

## Two tables

In the `search` database:

```sql
CREATE TABLE documents (
    id           text PRIMARY KEY,
    content_hash text NOT NULL,
    indexed_at   timestamptz NOT NULL
);
CREATE TABLE chunks (
    doc_id       text NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    ord          int  NOT NULL,
    body         text NOT NULL,
    content_hash text NOT NULL,
    model        text NOT NULL,
    embedding    vector(384) NOT NULL,
    PRIMARY KEY (doc_id, ord)
);
```

`documents` records what we last indexed for each source document, as a hash of its content. `chunks` holds the searchable pieces, each with its own hash and the name of the model that produced its embedding. In a real system you'd add the HNSW and GIN indexes, the tenant, and the access-control columns from [Retrieval access control](info:retrieval-access-control).

## Content hashes

A SHA-256 hash of a text is a short fingerprint: the same text always gives the same hash, and any change gives a different one. That gives two levels of skipping:

- **Document level.** Hash the whole document together with the model name. If the stored hash matches, nothing changed and the pipeline does no work at all for that document.
- **Chunk level.** When a document did change, hash each new chunk. If a chunk with that hash already exists for the document, reuse its embedding instead of calling the model again.

Including the model name in the document hash means switching models makes every document look changed, which is exactly right: vectors from two models can't be compared.

## The pipeline

The embedding call is faked: it turns the text into a deterministic random vector and counts how often it's called. That count is the number we care about. The corpus is 30 generated documents of 20 paragraphs each:

```java
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.sql.*;
import java.util.*;
import java.util.function.Function;

public class Ingest {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5433/search");
    static final String MODEL = "fake-embed-v1";
    static int embedCalls = 0;

    // Stand-in for an embeddings API: a deterministic 384-dimension vector derived from the text.
    static String embed(String text) {
        embedCalls++;
        var random = new Random(text.hashCode());
        var sb = new StringBuilder("[");
        for (int i = 0; i < 384; i++) {
            sb.append(i == 0 ? "" : ",").append((float) random.nextGaussian());
        }
        return sb.append("]").toString();
    }

    static String sha256(String text) {
        try {
            return HexFormat.of().formatHex(
                    MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8)));
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }

    static List<String> byParagraph(String doc) {
        return Arrays.stream(doc.split("\n\n")).map(String::strip).filter(p -> !p.isEmpty()).toList();
    }

    static List<String> byWindow(String doc) {
        String[] words = doc.split("\\s+");
        var chunks = new ArrayList<String>();
        for (int i = 0; i < words.length; i += 120) {
            chunks.add(String.join(" ", Arrays.copyOfRange(words, i, Math.min(i + 120, words.length))));
        }
        return chunks;
    }
```

Two chunkers: one splits on blank lines (paragraphs), the other cuts every 120 words regardless of structure. Now the core, which brings the index in line with the source:

```java
    // Brings the index in line with `source` (doc id -> text). Safe to run any number of times.
    static void ingest(Connection c, Map<String, String> source, Function<String, List<String>> chunker)
            throws SQLException {
        int skipped = 0, updated = 0;
        for (var doc : source.entrySet()) {
            String docHash = sha256(MODEL + "\n" + doc.getValue());
            try (var ps = c.prepareStatement("SELECT content_hash FROM documents WHERE id = ?")) {
                ps.setString(1, doc.getKey());
                try (var rs = ps.executeQuery()) {
                    if (rs.next() && rs.getString(1).equals(docHash)) {
                        skipped++;                       // unchanged document: no work at all
                        continue;
                    }
                }
            }
            // Embeddings we already paid for, by chunk hash.
            var known = new HashMap<String, String>();
            try (var ps = c.prepareStatement(
                    "SELECT content_hash, embedding::text FROM chunks WHERE doc_id = ? AND model = ?")) {
                ps.setString(1, doc.getKey());
                ps.setString(2, MODEL);
                try (var rs = ps.executeQuery()) {
                    while (rs.next()) known.put(rs.getString(1), rs.getString(2));
                }
            }
            var chunks = chunker.apply(doc.getValue());
            var vectors = new ArrayList<String>();
            for (String chunk : chunks) {
                vectors.add(known.computeIfAbsent(sha256(chunk), h -> embed(chunk)));
            }
            // Replace the document's chunks in one transaction: readers see old or new, never a mix.
            c.setAutoCommit(false);
            try (var del = c.prepareStatement("DELETE FROM chunks WHERE doc_id = ?");
                 var ins = c.prepareStatement("""
                         INSERT INTO chunks (doc_id, ord, body, content_hash, model, embedding)
                         VALUES (?, ?, ?, ?, ?, ?::vector)""");
                 var up = c.prepareStatement("""
                         INSERT INTO documents (id, content_hash, indexed_at) VALUES (?, ?, now())
                         ON CONFLICT (id) DO UPDATE SET content_hash = excluded.content_hash,
                                                        indexed_at = excluded.indexed_at""")) {
                up.setString(1, doc.getKey());
                up.setString(2, docHash);
                up.executeUpdate();
                del.setString(1, doc.getKey());
                del.executeUpdate();
                for (int i = 0; i < chunks.size(); i++) {
                    ins.setString(1, doc.getKey());
                    ins.setInt(2, i);
                    ins.setString(3, chunks.get(i));
                    ins.setString(4, sha256(chunks.get(i)));
                    ins.setString(5, MODEL);
                    ins.setString(6, vectors.get(i));
                    ins.addBatch();
                }
                ins.executeBatch();
                c.commit();
                updated++;
            } catch (SQLException e) {
                c.rollback();
                throw e;
            } finally {
                c.setAutoCommit(true);
            }
        }
        // Documents that disappeared from the source must disappear from the index.
        int deleted;
        try (var ps = c.prepareStatement("DELETE FROM documents WHERE NOT (id = ANY (?))")) {
            ps.setArray(1, c.createArrayOf("text", source.keySet().toArray()));
            deleted = ps.executeUpdate();                // chunks go with it: ON DELETE CASCADE
        }
        System.out.printf("skipped %d, updated %d, deleted %d, embedding calls %d%n",
                skipped, updated, deleted, embedCalls);
        embedCalls = 0;
    }
```

Three design decisions are worth reading slowly.

**Embed before the transaction.** The slow network calls happen first, outside any transaction. The transaction that follows only writes, so it holds locks for milliseconds. Calling a model API inside an open transaction would hold row locks and a connection for seconds, as you saw with long transactions in [Locks and deadlocks](info:locks-deadlocks).

**Replace the document atomically.** The `documents` upsert, the `DELETE` of old chunks, and the `INSERT` of new ones commit together. A search running at the same time sees either the old version of the document or the new one, never half of each. And because the `documents` row is written in the same transaction, a crash halfway leaves the old hash in place, so the next run simply redoes that document. Recovery is "run it again".

**Deletes come from comparing with the source.** Anything in `documents` that's no longer in the source listing is deleted, and `ON DELETE CASCADE` removes its chunks. Without this step, a document deleted at the source, perhaps because it was wrong or confidential, stays searchable forever.

The `main` method runs four scenarios against the same corpus: a first run, a second run with nothing changed, a run after adding one sentence to the start of every document, and a run after deleting one document. It starts with `TRUNCATE documents CASCADE` so the demo always starts empty:

```java
    static Map<String, String> corpus() {
        var random = new Random(42);
        String[] words = {"order", "refund", "parcel", "courier", "card", "return", "label", "warehouse",
                "delivery", "invoice", "discount", "account", "lamp", "sofa", "desk", "damaged"};
        var docs = new TreeMap<String, String>();
        for (int d = 1; d <= 30; d++) {
            var paragraphs = new ArrayList<String>();
            for (int p = 0; p < 20; p++) {
                var sb = new StringBuilder();
                for (int w = 0; w < 40; w++) sb.append(words[random.nextInt(words.length)]).append(' ');
                paragraphs.add(sb.toString().strip() + ".");
            }
            docs.put("doc-" + d, String.join("\n\n", paragraphs));
        }
        return docs;
    }

    public static void main(String[] args) throws SQLException {
        Function<String, List<String>> chunker = args.length > 0 && args[0].equals("window")
                ? Ingest::byWindow : Ingest::byParagraph;
        try (var c = DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"))) {
            c.createStatement().execute("TRUNCATE documents CASCADE");
            var source = corpus();
            System.out.print("first run:         ");
            ingest(c, source, chunker);
            System.out.print("second run:        ");
            ingest(c, source, chunker);
            source.replaceAll((id, text) -> "Updated on 30 December. " + text);   // one sentence per document
            System.out.print("after a small edit: ");
            ingest(c, source, chunker);
            source.remove("doc-30");
            System.out.print("after a deletion:   ");
            ingest(c, source, chunker);
        }
    }
}
```

## What one edit costs

The three Java blocks above, one after another, are the whole `Ingest.java`. Create the two tables first, then run it with paragraph chunks:

```bash
java -cp "lib/*" Ingest.java
```

```
first run:         skipped 0, updated 30, deleted 0, embedding calls 600
second run:        skipped 30, updated 0, deleted 0, embedding calls 0
after a small edit: skipped 0, updated 30, deleted 0, embedding calls 30
after a deletion:   skipped 29, updated 0, deleted 1, embedding calls 0
```

The first run embeds all 600 paragraphs. The second makes zero calls: that's idempotency, and it's the first test any ingestion pipeline should have. The edit changed the first paragraph of every document, so 30 of 600 chunks (5%) were re-embedded and the other 570 reused. The deletion removed one document and its chunks without any embedding.

Now the same scenarios with fixed 120-word windows:

```bash
java -cp "lib/*" Ingest.java window
```

```
first run:         skipped 0, updated 30, deleted 0, embedding calls 210
second run:        skipped 30, updated 0, deleted 0, embedding calls 0
after a small edit: skipped 0, updated 30, deleted 0, embedding calls 210
after a deletion:   skipped 29, updated 0, deleted 1, embedding calls 0
```

Windows make fewer, bigger chunks, so the first run is cheaper. But four words added at the start shifted every window boundary in every document, every chunk got a new hash, and all 210 were re-embedded: 100%. The same thing happens on real documents; in one small experiment, one sentence added to each of 29 long documents meant re-embedding every fixed-window chunk (all 611; there had been 610, and the edit added one), but only 40 of 617 paragraph chunks.

Chunk boundaries that follow the document's structure (headings, paragraphs, list items) are stable under edits. For a corpus edited every day, that's the difference between re-embedding a few percent and re-embedding everything, which is both the bill and the load on the index.

## Two pipelines at once

A scheduled job takes longer than usual, the next run starts, and now two copies are replacing the same document. You can reproduce the core of it with two psql sessions on a small table with the same primary key as `chunks`:

```sql
CREATE TABLE race (doc_id text, ord int, body text, PRIMARY KEY (doc_id, ord));
INSERT INTO race VALUES ('doc-1', 0, 'old');
```

Session A replaces the document's chunks and doesn't commit yet:

```sql
BEGIN;
DELETE FROM race WHERE doc_id = 'doc-1';
INSERT INTO race VALUES ('doc-1', 0, 'from A');
```

Session B does the same in a second terminal. Its `DELETE` hangs, waiting for A. Commit A, and B continues:

```sql
BEGIN;
DELETE FROM race WHERE doc_id = 'doc-1';
INSERT INTO race VALUES ('doc-1', 0, 'from B');
```

Session B prints this; type `ROLLBACK` to end its failed transaction:

```
BEGIN
DELETE 0
ERROR:  duplicate key value violates unique constraint "race_pkey"
DETAIL:  Key (doc_id, ord)=(doc-1, 0) already exists.
ROLLBACK
```

B's `DELETE` waited for A's lock on the old row. When A committed, that row was gone, so B deleted nothing. B's `INSERT` then hit A's newly committed row. Under [read committed](info:isolation), B's `DELETE` had started before A's insert committed, so it never saw the new row. Both copies also paid for the same embeddings.

The fix is to make one pipeline run per document at a time. A transaction-level advisory lock on the document's id, taken as the first statement of the transaction, does it:

```sql
SELECT pg_advisory_xact_lock(hashtext(?));   -- the document id
```

With that line in both sessions, B waited for A to commit, then its `DELETE` (a new statement with a fresh snapshot) removed A's chunks, and its `INSERT` succeeded. Better still, don't let two runs overlap at all: take a session-level advisory lock for the whole run, or turn the pipeline into a queue of documents processed by workers with `FOR UPDATE SKIP LOCKED`, as in [Job worker](info:job-worker).

## Permissions change without content changing

If a document moves from "everyone" to "HR only", its text didn't change, so its hash didn't change, and the pipeline above skips it. The chunks keep the old permissions, and search keeps showing it to everyone. Store access metadata with the chunks and sync it on every run, separately from the content hash. It's a cheap `UPDATE`, with no embedding involved. How quickly a permission change reaches the index is a security property, with its own metric and alert. [Retrieval access control](info:retrieval-access-control) builds on this.

## Changing the embedding model

You'll switch models: a better one comes out, or a provider retires yours. Vectors from different models are not comparable, and a new model may have a different number of dimensions. Treat it as a migration with a blue/green cutover:

1. Add a new column or table for the new model, with its own `vector(d)` type and index.
2. Backfill it in the background, throttled, so it doesn't starve the normal incremental runs. Resumable, using the same content hashes with the new model name.
3. Evaluate both on the same set of questions; [Eval datasets](https://balaji1202.github.io/aiengineering.info/eval-datasets.html) on aiengineering.info covers building that set.
4. Send a sample of live queries to both and compare.
5. Switch reads behind a flag, as in [Ship behind a flag](info:ship-behind-a-flag), and keep the old column for a rollback period.
6. Drop the old column and index.

Queries must use the same model as the column they search. Store the model name with every chunk, as the `chunks` table does, so you can tell which is which.

## Running it in production

The demo is one loop. A production pipeline is a small distributed system:

- **A queue of work.** Source changes (webhooks, change data capture, a periodic listing) become one job per document. Workers take jobs, so you can scale them and retry one document without redoing all of them.
- **Retries and dead letters.** Embedding calls fail and get rate-limited. Retry with backoff and jitter, as in [Reliability patterns](info:reliability-patterns). A document that fails every time (a corrupt PDF, a page with no text) goes to a dead-letter table with its error, and the rest continue.
- **Batching.** Embedding APIs accept many texts per request, which is usually cheaper and faster than one call each.
- **Quality checks.** Reject empty chunks, chunks over the model's token limit, and text that is mostly extraction garbage. Keep the raw source and the extracted text so you can debug what the model saw.
- **Metrics.** Documents processed, chunks embedded versus reused (the reuse ratio is a health signal: if it suddenly drops to zero, something is changing every chunk), failures by reason, embedding latency and cost, and freshness: the age of the oldest source change not yet searchable.

## Summary

- An ingestion pipeline fetches, extracts, chunks, embeds, and writes documents into the search tables. Embedding is the expensive step; the pipeline's job is to call it rarely.
- Hash each document with the model name to skip unchanged documents, and each chunk to reuse embeddings you already paid for. Running the pipeline twice must make zero embedding calls.
- Embed outside the transaction, then replace a document's chunks and its stored hash in one short transaction, so readers never see a mix and a crash is fixed by rerunning.
- Delete what disappeared from the source, or deleted documents stay searchable.
- Structure-aware chunks are stable under edits: one sentence re-embedded 5% of paragraph chunks and 100% of fixed-window chunks.
- Two runs replacing the same document can fail with a duplicate key. Serialize per document with `pg_advisory_xact_lock`, or use a job queue with `SKIP LOCKED`.
- Sync permissions on every run, independently of the content hash.
- A model change is a blue/green migration: new column, throttled backfill, evaluation, flag, cutover, cleanup.
