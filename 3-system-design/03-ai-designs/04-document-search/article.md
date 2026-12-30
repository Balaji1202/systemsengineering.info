# Design: document search with permissions

Most companies have the same complaint: "I know we wrote it down somewhere." The documents are spread across shared drives, a wiki, a ticketing system and chat exports, and each has its own search box with its own idea of relevance. This design is one search box over all of them, with keyword and semantic search, that never shows anyone a document they couldn't open at the source.

The prompt:

> Design search over all of a 20,000-person company's documents: semantic and keyword, respecting each source's permissions.

The [assistant platform](info:ai-assistant-platform) and the [support bot](info:rag-support-bot) had small corpora and treated retrieval as a component. Here retrieval *is* the product, the corpus is large enough to need sharding, and permissions are the hardest part. Part 2's search section covers the building blocks: [full-text search](info:full-text-search), [vector indexes](info:vector-indexes), [hybrid search](info:hybrid-search), [ingestion pipelines](info:ingestion-pipelines) and [retrieval access control](info:retrieval-access-control). This article puts them together at scale.

## Requirements

**Functional:**

- Search across sources (drive, wiki, tickets) with one query; results show title, snippet, source, last update and a link to the original.
- Keyword matches (names, codes, error messages) and semantic matches ("how do I expense a conference?" finds the "Travel and training reimbursement" page).
- Filters: source, author, date range.
- Freshness: a new or edited document is searchable within minutes.
- The same retrieval serves RAG features, like the assistant platform, through an internal API.

**Non-functional:**

- **Permissions are exact.** Results, snippets, counts and suggestions never reveal a document the user can't open. A revoked permission takes effect within minutes.
- **Latency:** p95 under 500 ms for results, including reranking.
- **Relevance** measured on a judged query set and from click data.
- **Availability:** search is useful, not critical; a degraded result (keyword only) beats an error.

## Estimates

Assumptions: 30 million documents averaging 5 chunks; 768-dimension embeddings stored as half-precision floats; 20,000 employees each searching 15 times a working day; 1% of documents change per day.

- **Chunks:** 30 M × 5 = **150 million**.
- **Vectors:** 150 M × 768 × 2 bytes ≈ **230 GB**, plus the HNSW graph (tens of GB) and the chunk text and keyword index (a similar amount again). Roughly **half a terabyte**. HNSW performs well only when the graph and vectors stay in memory, so this is **several machines**: say 8 shards of about 60 GB each, each with a replica.
- **Queries:** 20,000 × 15 = 300,000 per day. In about 8 working hours that's 10 per second, **30 at peak**. Each query fans out to 8 shards for keyword and vector search: **about 500 shard queries per second**.
- **Changes:** 300,000 documents per day. With content hashing, perhaps a fifth of their chunks really change: about **300,000 embeddings per day**, a few per second. Cheap.
- **Re-embedding everything** (a new embedding model): 150 M chunks × about 400 tokens = **60 billion tokens**. At 1,000 chunks per second that's about 42 hours of embedding, and a real bill. A model migration is a planned project, not a config change.

The conclusions: the index must be **sharded**; queries are a **scatter-gather** across shards, so tail latency matters; incremental ingestion is cheap but full rebuilds are expensive; and the query load is light enough that **reranking every query is affordable**.

## API

```text
GET  /search?q=travel+policy&source=wiki&updatedAfter=2026-01-01&cursor=...
     -> {results: [{docId, title, url, snippet, source, updatedAt}], nextCursor}

POST /retrieve {query, k, filters}             (internal, for RAG features: chunks, not documents)
     -> {chunks: [{docId, ordinal, text, score}]}

POST /connectors/{id}/resync                   (admin)
```

Both search endpoints take the user from the request's authentication, never from a parameter: the internal `/retrieve` is called by other services *on behalf of* a user, with a token that carries that user's identity. Notice what the API doesn't return: a total count of matches. "About 1,240 results" computed before permission filtering would leak how many documents match a secret term ("layoffs").

## The core decision

**Apply permissions inside the search.** [Retrieval access control](info:retrieval-access-control) showed why filtering *after* the search fails: results come back nearly empty, and any snippet, count or code path computed before the filter leaks. An index per user would be perfectly isolated, and 20,000 copies of it. So store each document's ACL in the index and apply the user's permission set **inside** both searches, so only permitted chunks are ever ranked.

Two details make pre-filtering work at this scale:

1. **Store principals, not users.** A document's ACL is a list of principals: `user:ana`, `group:finance`, `group:all-staff`, as the source system defines them. At query time, expand the user into their principals (their id plus every group they belong to, including nested groups), cached for a minute or two. A change in group membership then changes nothing in the index. If you expanded groups into users at index time, adding one person to `all-staff` would rewrite 30 million documents.
2. **Filter both searches.** The keyword search and the vector search each apply the same filter before ranking; fusion only ever sees permitted chunks.

In SQL, with Postgres's array overlap operator (`&&`) on a GIN-indexed ACL column:

```sql
SELECT d.title, round(ts_rank(c.tsv, q)::numeric, 3) AS rank
FROM chunks c
JOIN documents d ON d.id = c.doc_id,
     websearch_to_tsquery('english', 'travel policy') q
WHERE c.tsv @@ q
  AND NOT d.deleted
  AND d.acl && :'principals'::text[]
ORDER BY rank DESC
LIMIT 10;
```

For an engineer, `principals = {user:ana,group:all-staff,group:engineering}`:

```
     title     | rank
---------------+-------
 Travel policy | 0.099
```

For the CFO, `{user:cfo,group:all-staff,group:finance}`:

```
     title     | rank
---------------+-------
 Q3 board deck | 0.113
 Travel policy | 0.099
```

Same query, same index, different results, and the board deck never reaches Ana's ranking step.

## Data model

```sql
CREATE TABLE documents (
    id          bigint PRIMARY KEY,
    source      text NOT NULL,                  -- 'drive', 'wiki', 'tickets'
    source_id   text NOT NULL,
    title       text NOT NULL,
    url         text NOT NULL,
    updated_at  timestamptz NOT NULL,
    acl         text[] NOT NULL,                -- principals allowed to read: 'user:ana', 'group:finance'
    acl_version bigint NOT NULL,                -- from the source; older updates are ignored
    deleted     boolean NOT NULL DEFAULT false,
    UNIQUE (source, source_id)
);
CREATE INDEX documents_acl ON documents USING gin (acl);

CREATE TABLE chunks (
    doc_id       bigint NOT NULL REFERENCES documents,
    ordinal      int    NOT NULL,
    body         text   NOT NULL,
    content_hash text   NOT NULL,               -- skip re-embedding unchanged chunks
    tsv          tsvector GENERATED ALWAYS AS (to_tsvector('english', body)) STORED,
    -- embedding halfvec(768),                  -- pgvector; see the vector-indexes article
    PRIMARY KEY (doc_id, ordinal)
);
CREATE INDEX chunks_tsv ON chunks USING gin (tsv);
```

This is one shard's schema. In a dedicated search engine (OpenSearch, Vespa, a vector database) the same fields become document fields, and the ACL becomes a filter clause. Either way, two choices matter: the ACL lives on the **document** and is joined or copied to chunks, so a permission change updates one row (or a few) rather than re-embedding; and `acl_version` lets the ACL updater ignore an out-of-order older event.

## Architecture

![Document search architecture](document-search-architecture.svg)

**Ingestion.** **Connectors** receive change notifications from each source ([webhooks](info:webhooks)) and also crawl periodically, because webhooks get lost. They authenticate to each SaaS source with tokens that must be stored, refreshed and scoped carefully ([SaaS OAuth tokens](info:saas-oauth-tokens)). Each change goes to a **change log** in Kafka, keyed by document id so changes to one document stay in order ([partitions and keys](info:partitions-keys)). Two consumer groups read it:

- **Content workers** fetch the document, extract text, chunk it, hash each chunk, embed only new or changed chunks, and write them to the document's shard.
- **ACL workers** handle permission-only changes. They update the `acl` field and nothing else, so a sharing change is visible in seconds, not after a queue of re-embeddings. This fast path is the reason the two are separate.

**Query.** The **query service** authenticates the user, expands their principals from the **group expansion** cache (fed by the identity provider), and sends keyword and vector queries with the principal filter to **every shard** in parallel. It fuses the lists with reciprocal rank fusion, sends the top 50 to a **reranker**, and, for the final page of results, optionally **re-checks** permissions against the source system.

If you sell this search as a product to many companies instead of running it for one, add a tenant id to every row and every query, and decide which tenants share shards ([tenant isolation](info:tenant-isolation)). The permission filter then has two layers: the tenant, and the principals within it.

## Deep dives

### Permissions in depth

- **Group expansion** is a cache with a short TTL. A user removed from a group keeps access for at most the TTL; pick it with security, and make an explicit "revoke now" path (on offboarding) that invalidates the cache.
- **Propagation delay** from a sharing change at the source to the index is a security metric: measure it continuously by changing a canary document's ACL every few minutes and searching for it as a test user. Alert when it exceeds the target.
- **Deletes** must be fast too: a deleted document is marked `deleted` by the fast path, and removed from chunks later.
- **Source re-check** on the final 10 results (call the source's "can user X read doc Y?" API) is defense in depth against a stale index. It costs a few calls per query; with a short cache, it's affordable at 30 queries per second. If the source is slow, drop the result rather than show it.
- **Complex permission models** (inherited folder permissions, link sharing, "anyone in the domain with the link") need modeling per source. Systems like Google's Zanzibar handle relationships such as "viewer of the parent folder" centrally; most companies approximate by flattening a document's effective principals at ingestion, and re-flattening when a folder's permissions change.

### Filtered vector search

Vector indexes are built for "nearest neighbors", not "nearest neighbors among the 0.1% of documents this user may see". With an HNSW index, a restrictive filter can make the graph walk find fewer than k permitted results ([vector indexes](info:vector-indexes)). The approaches:

- **Let the index keep searching.** Some engines, including pgvector through its iterative index scans, continue the walk until enough rows pass the filter, at higher cost. Check that your version has them and how they're configured.
- **Switch strategy by selectivity.** If the user's permitted set is small (a contractor in two groups), skip the approximate index and score the permitted chunks exactly. It's a small set, so it's fast.
- **Partition by large, common principals.** If `all-staff` documents dominate, keep them in their own partition, where most users' filter is trivially true.

Measure recall@k with filters on, for users with narrow and with broad access. An index that's excellent for admins and useless for new hires is a common, invisible failure.

### Sharding and the fan-out tail

Shard by a hash of the document id: shards stay balanced, and any document's updates go to one place ([partitioning](info:partitioning)). The cost is that every query touches every shard, so the query's latency is the **slowest** of 16 sub-queries. If each sub-query has a 1% chance of being slow, a query that waits for all of them is slow about 15% of the time ([tail latency](info:tail-latency)). The mitigations:

- **Replicas and hedged requests:** if a shard hasn't answered in its p95 time, send the same sub-query to its replica and take the first answer.
- **Partial results:** if a shard misses a deadline, return results without it and mark the response as partial, rather than failing.
- **Keep shards small** enough that each fits in memory with room to spare.

Sharding by source or department instead would let some queries skip shards, but creates hot shards (the wiki everyone uses) and couples the data layout to the org chart.

### Relevance

[Hybrid search](info:hybrid-search) with reciprocal rank fusion handles both "ERR_CONN_4412" and "how do I expense a conference". On top of it:

- A **reranker** (a cross-encoder model) re-scores the top 50 fused results ([retrieval and reranking](https://balaji1202.github.io/aiengineering.info/retrieval-reranking.html)). At 30 queries per second that's 1,500 pairs per second: plan GPU or API capacity for it.
- **Freshness and authority signals:** a mild boost for recently updated and frequently opened documents; a penalty for documents marked archived.
- **Measure** with a judged set of a few hundred real queries with graded relevance, reporting recall@50 (did retrieval find it?) and nDCG@10 (did ranking put it on top?), plus clicks: the position of the first click, and queries with no click at all. Treat query logs as sensitive: they reveal what people look for.

### Ingestion at scale

- **Incremental by hash.** Chunk deterministically (by headings and paragraphs), hash each chunk, and embed only new hashes. An edit to one paragraph re-embeds one or two chunks, not the whole document.
- **Backpressure.** A bulk import (a new source with 5 million files) must not starve live updates: a separate, rate-limited topic for backfills. The sources' own APIs have rate limits too ([external rate limits](info:external-rate-limits)).
- **Embedding model migration.** Vectors from two models aren't comparable. Build a new index alongside the old one (blue/green), backfill it over days within a budget, evaluate on the judged set, switch the query service, then delete the old one.
- **Reconciliation.** A daily job compares each source's document list and ACLs with the index and repairs differences; it catches lost webhooks and connector bugs.

## Failure modes

| Failure | What happens | Response |
|---|---|---|
| Stale ACL after a revocation | User sees a document they lost access to | Fast ACL path; propagation canary and alert; source re-check on final results |
| Group cache stale | Same | Short TTL; explicit invalidation on offboarding |
| Post-filter bug or pre-filter count | Leak through counts, snippets or suggestions | Never compute anything user-visible before the permission filter |
| One shard slow | Query p99 spikes | Hedged requests to replicas, per-shard deadline, partial results |
| Shard down | Missing results | Replica takes over; mark results partial if both are down |
| Embedding service down | New documents not searchable semantically | Index keyword fields first; embed when it recovers |
| Reranker down or slow | Latency or errors | Skip reranking; return fused results |
| Webhooks lost | Index drifts from sources | Periodic crawl and daily reconciliation |
| Restrictive filter | Few or no vector results | Iterative scans or exact search over a small permitted set |
| Bulk import | Live updates delayed | Separate, rate-limited backfill topic |

## Trade-offs

- **Pre-filter or post-filter.** Pre-filtering is correct and harder; post-filtering is easy and leaks or returns nothing. Not a real choice, but name it.
- **Freshness and cost.** Webhooks plus a crawl cost more than a nightly crawl; permissions on the fast path are non-negotiable, content freshness is tunable.
- **Recall and latency.** Higher HNSW search parameters, more candidates for the reranker and hedging all improve results and cost time or money.
- **Sharding scheme.** Hash sharding balances load and fans out every query; domain sharding narrows queries and creates hot spots.
- **Build or buy.** A managed search or vector service saves operations; check that it supports filtered vector search with the selectivity you need and that ACL updates don't require re-indexing documents.

## In the interview

Use the same 45-minute pace as in the [assistant platform](info:ai-assistant-platform#in-the-interview): about 8 minutes of requirements and numbers, 15 for the API, core decision and architecture, 15 to 20 for deep dives, and 5 for failure modes and trade-offs.

### The first five minutes

Ask about the sources, the number of documents, how permissions work at each source (users, groups, folders, links), how fresh results must be, and how many employees search. Estimate: about 150 million chunks, half a terabyte of index, 30 queries per second at peak. Conclude: "the index needs sharding, the load is light, and the hard part is permissions: exact, fast to revoke, and applied before ranking."

### Three deep dives to expect

1. **Permissions:** pre- versus post-filtering, principals versus users, revocation latency, what leaks through counts and snippets.
2. **Scaling the index:** sharding, fan-out tail latency, filtered vector search.
3. **Ingestion:** incremental updates, the ACL fast path, embedding model migration.

### Trade-offs to name

Pre- versus post-filter; freshness versus ingestion cost; recall versus latency; hash versus domain sharding.

### Common mistakes

- Filtering after retrieval, or showing counts computed before the filter.
- Expanding groups into users in the index.
- Treating a permission change like a content change, so it waits behind re-embedding.
- Ignoring that filtered HNSW queries can return too few results.
- Forgetting the cost and time of re-embedding everything when the model changes.
- One giant shard, or sharding without a plan for the slowest shard.

## Summary

- The corpus is big enough to shard; the query load is light; permissions are the hardest part.
- Core decision: pre-filter inside both keyword and vector search, with ACLs stored as principals and users expanded to principals at query time.
- Permission changes take a fast, metadata-only path; propagation delay is measured with a canary and alerted on.
- Never compute anything visible (counts, snippets, suggestions) before the permission filter.
- Hash sharding fans out every query: use replicas, hedged requests, deadlines and partial results.
- Filtered vector search needs a strategy: iterative scans, exact search for small permitted sets, partitions for common principals.
- Incremental, hash-based ingestion is cheap; an embedding model migration is a blue/green project.
