deep: true

---

# Semantic caching

This is a deep dive. It builds on [Vector indexes](info:vector-indexes) and on cache basics from [Caching patterns](info:caching-patterns), and it uses the scoping rules that [Retrieval access control](info:retrieval-access-control) explains in full. You can skip it and continue with [Retrieval access control](info:retrieval-access-control); nothing else in the guide depends on this article.

You cache HTTP responses by URL, and the rule is crisp: same key, same answer. A semantic cache tries something bolder for questions in natural language. If a new question is similar enough to one already answered, it returns the stored answer and skips the model call that would cost money and seconds. "How can I exit a loop before it ends?" gets the answer computed for "How do I leave a loop early?".

That can save a lot. It can also serve a confident, wrong answer to a question that only looks similar, or serve one user's answer to another user. This article builds a semantic cache in Postgres, shows both failure modes, and gives the rules that make it safe enough, when it's worth it at all.

## Cheaper options first

Two kinds of caching come before a semantic cache, and both are safe:

- **Prompt caching** at the model provider reuses the processing of a long, unchanging prompt prefix (system prompt, tool definitions, documents). The answer is still computed fresh for every question; only the repeated prefix is cheaper. [Prompt caching](https://balaji1202.github.io/aiengineering.info/prompt-caching.html) on aiengineering.info covers it.
- **An exact cache** keyed by the normalized question text: lowercased, whitespace collapsed, trailing punctuation removed. "How do I leave a loop early?" and "how do I leave a loop early" become the same key. It never returns an answer to a different question.

Measure the hit rate of the exact cache on real traffic before building anything more. For FAQ-style traffic it's often high enough. A semantic cache only adds hits for paraphrases, and every one of those extra hits carries a risk.

## The cache table

The cache lives in Postgres next to the search tables, in the `search` database. Three dimensions stand in for an embedding model's output, to keep the vectors readable; a real cache would use `vector(384)` or whatever the model produces, with an HNSW index once it grows:

```sql
CREATE TABLE answer_cache (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- the scope: an entry may only be served to a request with exactly these values
    tenant_id      int    NOT NULL,
    acl_key        text   NOT NULL,        -- e.g. the user's sorted groups, or a hash of them
    model          text   NOT NULL,
    prompt_version text   NOT NULL,
    -- the entry
    question       text   NOT NULL,
    question_hash  text   NOT NULL,        -- sha-256 of the normalized question
    embedding      vector(3) NOT NULL,
    answer         text   NOT NULL,
    source_docs    text[] NOT NULL,        -- documents the answer was built from
    created_at     timestamptz NOT NULL DEFAULT now(),
    expires_at     timestamptz NOT NULL
);
CREATE UNIQUE INDEX answer_cache_exact
    ON answer_cache (tenant_id, acl_key, model, prompt_version, question_hash);
CREATE INDEX answer_cache_docs ON answer_cache USING gin (source_docs);
```

The first four columns are the scope. An answer depends on more than the question: on whose documents were searched, which of them the user was allowed to see, which model wrote it, and which version of the prompt. A request may only be served an entry whose scope matches exactly. Leaving any of these out of the lookup is a bug, and leaving out the tenant or `acl_key` is a data leak: the answer to "what are our salary bands?" for an HR user, served to someone who isn't in HR.

`source_docs` records which documents the answer was built from, so the entry can be invalidated when one of them changes. `expires_at` bounds how stale an answer can get even if invalidation misses something.

## Exact first, then nearest

The cache in Java. `lookup` tries the exact key first, then the nearest cached question in the same scope, and accepts it only above a similarity threshold. Cosine similarity is `1 - (embedding <=> q)`:

```java
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.sql.*;
import java.time.Duration;
import java.util.*;

public class SemanticCache {
    static final String URL = System.getenv().getOrDefault("DB_URL", "jdbc:postgresql://localhost:5433/search");

    // Everything the answer depends on besides the question itself.
    record Scope(int tenant, String aclKey, String model, String promptVersion) {}

    record Hit(String kind, double similarity, String question, String answer) {}

    static String normalize(String q) {
        return q.strip().toLowerCase(Locale.ROOT).replaceAll("\\s+", " ").replaceAll("[?.!]+$", "");
    }

    static String sha256(String text) throws Exception {
        return HexFormat.of().formatHex(
                MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8)));
    }

    static Optional<Hit> lookup(Connection c, Scope s, String question, String vector, double threshold)
            throws Exception {
        // 1. Exact: same normalized text in the same scope.
        try (var ps = c.prepareStatement("""
                SELECT question, answer FROM answer_cache
                WHERE tenant_id = ? AND acl_key = ? AND model = ? AND prompt_version = ?
                  AND question_hash = ? AND expires_at > now()""")) {
            bindScope(ps, s);
            ps.setString(5, sha256(normalize(question)));
            try (var rs = ps.executeQuery()) {
                if (rs.next()) return Optional.of(new Hit("exact", 1.0, rs.getString(1), rs.getString(2)));
            }
        }
        // 2. Semantic: the nearest cached question in the same scope, if it is close enough.
        try (var ps = c.prepareStatement("""
                SELECT question, answer, 1 - (embedding <=> ?::vector) AS similarity FROM answer_cache
                WHERE tenant_id = ? AND acl_key = ? AND model = ? AND prompt_version = ?
                  AND expires_at > now()
                ORDER BY embedding <=> ?::vector
                LIMIT 1""")) {
            ps.setString(1, vector);
            ps.setInt(2, s.tenant());
            ps.setString(3, s.aclKey());
            ps.setString(4, s.model());
            ps.setString(5, s.promptVersion());
            ps.setString(6, vector);
            try (var rs = ps.executeQuery()) {
                if (rs.next() && rs.getDouble(3) >= threshold) {
                    return Optional.of(new Hit("semantic", rs.getDouble(3), rs.getString(1), rs.getString(2)));
                }
            }
        }
        return Optional.empty();
    }

    static void put(Connection c, Scope s, String question, String vector, String answer,
                    List<String> sourceDocs, Duration ttl) throws Exception {
        try (var ps = c.prepareStatement("""
                INSERT INTO answer_cache (tenant_id, acl_key, model, prompt_version,
                                          question, question_hash, embedding, answer, source_docs, expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?::vector, ?, ?, now() + ? * interval '1 second')
                ON CONFLICT (tenant_id, acl_key, model, prompt_version, question_hash) DO UPDATE
                SET answer = excluded.answer, source_docs = excluded.source_docs,
                    created_at = now(), expires_at = excluded.expires_at""")) {
            bindScope(ps, s);
            ps.setString(5, question);
            ps.setString(6, sha256(normalize(question)));
            ps.setString(7, vector);
            ps.setString(8, answer);
            ps.setArray(9, c.createArrayOf("text", sourceDocs.toArray()));
            ps.setLong(10, ttl.toSeconds());
            ps.executeUpdate();
        }
    }

    // Called by the ingestion pipeline when a document changes or is deleted.
    static int invalidate(Connection c, String docId) throws SQLException {
        try (var ps = c.prepareStatement("DELETE FROM answer_cache WHERE source_docs @> ARRAY[?::text]")) {
            ps.setString(1, docId);
            return ps.executeUpdate();
        }
    }

    static void bindScope(PreparedStatement ps, Scope s) throws SQLException {
        ps.setInt(1, s.tenant());
        ps.setString(2, s.aclKey());
        ps.setString(3, s.model());
        ps.setString(4, s.promptVersion());
    }

    static void ask(Connection c, Scope s, String question, String vector, double threshold) throws Exception {
        var hit = lookup(c, s, question, vector, threshold);
        System.out.printf("tenant %d  %-50s -> %s%n", s.tenant(), question,
                hit.map(h -> "%s hit (%.3f): %s".formatted(h.kind(), h.similarity(), h.answer()))
                   .orElse("miss"));
    }

    public static void main(String[] args) throws Exception {
        var larkspur = new Scope(1, "everyone", "model-a", "prompt-v3");
        var birchwood = new Scope(2, "everyone", "model-a", "prompt-v3");
        // Toy 3-dimension vectors standing in for an embedding model's output.
        String leaveLoop = "[1, 0.2, 0]", exitLoop = "[0.8, 0.1, 0.45]", skipRest = "[0.85, 0.6, 0]";
        try (var c = DriverManager.getConnection(URL, "postgres", System.getenv("PGPASSWORD"))) {
            c.createStatement().execute("TRUNCATE answer_cache");
            put(c, larkspur, "How do I leave a loop early?", leaveLoop,
                    "Use break.", List.of("python-loops"), Duration.ofHours(24));

            ask(c, larkspur, "how do I leave a loop early", leaveLoop, 0.85);
            ask(c, larkspur, "How can I exit a loop before it ends?", exitLoop, 0.85);
            ask(c, larkspur, "How do I skip the rest of the current loop pass?", skipRest, 0.85);
            ask(c, larkspur, "How do I skip the rest of the current loop pass?", skipRest, 0.95);
            ask(c, birchwood, "How do I leave a loop early?", leaveLoop, 0.85);
            System.out.println("invalidated " + invalidate(c, "python-loops") + " entries for python-loops");
            ask(c, larkspur, "How do I leave a loop early?", leaveLoop, 0.85);
        }
    }
}
```

The scope is part of every `WHERE` clause, including the vector search, so the nearest neighbor is chosen only among entries this request may see. Filtering by scope after finding the nearest entry would have the same problem as filtering search results after the search in [Retrieval access control](info:retrieval-access-control).

```bash
java -cp "lib/*" SemanticCache.java
```

```
tenant 1  how do I leave a loop early                        -> exact hit (1.000): Use break.
tenant 1  How can I exit a loop before it ends?              -> semantic hit (0.871): Use break.
tenant 1  How do I skip the rest of the current loop pass?   -> semantic hit (0.914): Use break.
tenant 1  How do I skip the rest of the current loop pass?   -> miss
tenant 2  How do I leave a loop early?                       -> miss
invalidated 1 entries for python-loops
tenant 1  How do I leave a loop early?                       -> miss
```

Line by line:

1. Different case, no question mark: the normalized text matches, an exact hit.
2. A paraphrase at similarity 0.871, above the 0.85 threshold: a correct semantic hit.
3. A different question, "skip the rest of the current loop pass" is about `continue`, not `break`, at similarity 0.914. That's higher than the real paraphrase, so the cache answers "Use break." That's wrong.
4. The same question with a threshold of 0.95 is a miss, and would get a fresh, correct answer. But at 0.95 line 2 would have missed too.
5. The same question from another tenant: a miss, because the scope differs.
6. and 7. After the source document changed, invalidation removed the entry, and the next ask is a miss.

## When similar is not the same

The toy vectors in the demo were chosen to mirror what happens with a real model. Here is one measurement with a real embedding model on Python questions (a small experiment; your model and data will give different numbers, so treat it as an illustration and measure your own): 15 pairs of paraphrases (same intent, same answer) and all 105 pairs of different questions from the same domain:

```
paraphrase pairs (15):            cosine min 0.619, median 0.806, max 0.914
different-question pairs (105):   cosine median 0.607, 95th percentile 0.723, max 0.813
```

The distributions overlap. "How do I leave a loop before it has finished?" (`break`) and "How do I skip the rest of the current loop pass?" (`continue`) scored 0.813, higher than the median paraphrase pair. Embeddings measure how close two texts are in topic, not whether they have the same answer.

Sweeping the threshold over those pairs shows the trade-off. "Closest-related" are four hand-picked pairs of different questions on neighboring topics, such as `break` and `continue`, or `nonlocal` and `global`:

| Threshold | Paraphrases served | Different questions wrongly served | Closest-related pairs wrongly served |
|---|---|---|---|
| 0.70 | 13 of 15 (87%) | 12 of 105 (11.4%) | 3 of 4 |
| 0.75 | 11 of 15 (73%) | 3 of 105 (2.9%) | 2 of 4 |
| 0.80 | 8 of 15 (53%) | 2 of 105 (1.9%) | 1 of 4 |
| 0.85 | 4 of 15 (27%) | 0 of 105 (0%) | 0 of 4 |
| 0.90 | 1 of 15 (7%) | 0 of 105 (0%) | 0 of 4 |

To avoid every wrong answer in this sample, the threshold had to be 0.85, where only 27% of paraphrases hit the cache. At 0.75, a threshold that looks useful with 73% of paraphrases hitting, about 3% of unrelated questions and half of the closest pairs got someone else's answer. There was no threshold with both a high hit rate and no wrong hits. This was a small sample with one model in one domain; your numbers will differ, but measure them before assuming the shape will.

## Rules for a safer semantic cache

- **Choose the threshold from labeled pairs of your own traffic,** and report the wrong-hit rate next to the hit rate. A hit rate alone always argues for a lower threshold.
- **Cache only what is cheap to get wrong:** public FAQs, documentation, answers that don't depend on who is asking. Never answers built from private data unless the scope includes the tenant and permissions, and never answers that depend on time ("what's my order status?").
- **Put the whole scope in the key and in the vector search's `WHERE` clause:** tenant, permissions, language, model, and prompt version. A new prompt version should start with an empty cache for that version.
- **Invalidate by source document.** The ingestion pipeline from [Ingestion pipelines](info:ingestion-pipelines) knows when a document changes or is deleted; have it call `invalidate`. Keep a TTL as a backstop.
- **Verify on hit** when the stakes justify it: a small, cheap model or a reranker asks "does this cached answer address this question?" before serving it. That costs part of what the cache saved.
- **Let users and operators bypass it.** "Regenerate" should skip the cache, and a flag should turn it off during an incident.
- **Watch quality, not just hits.** Sample cached answers for review and compare complaint or thumbs-down rates for cached versus fresh answers.

## Is it worth it?

Do the arithmetic for your own traffic. Suppose a model call costs $0.01 and takes 2 seconds, and at a safe threshold 20% of requests hit the semantic cache beyond what the exact cache already catches. That saves $0.002 per request on average and 2 seconds for one request in five. At a million requests a month that's $2,000, set against an embedding call on every request (to look up the cache), a vector index to run, invalidation wiring, a verification step, and the risk of wrong answers. For some products that's clearly worth it; for many, exact caching plus prompt caching delivers most of the benefit with none of the risk.

## Summary

- A semantic cache serves a stored answer when a new question is similar enough to a cached one. It saves model calls and can serve wrong or leaked answers.
- Use prompt caching and an exact cache on normalized text first; measure their hit rate before adding similarity.
- The cache entry's scope (tenant, permissions, model, prompt version) must be in the key and in the vector search's `WHERE` clause.
- Paraphrases and different questions overlap in similarity: in the source's measurement, a `break` and a `continue` question scored 0.813, above the median paraphrase.
- A threshold with no wrong hits on that sample (0.85) served only 27% of paraphrases. Choose it from your own labeled pairs and track the wrong-hit rate.
- Invalidate entries when their source documents change, keep a TTL, allow bypass, and sample cached answers for quality.
