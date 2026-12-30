**The workload flips.** Dispatch was write-heavy (200,000 updates per second, 60 queries per second). Restaurants are read-heavy: 50,000 queries per second against a dataset that changes a few thousand times a day.

**Estimate.** 10 million restaurants × ~1 KB (name, location, hours, cuisine, rating) ≈ 10 GB. Including indexes, it fits comfortably in memory on a single machine, so you **replicate** it rather than shard it: every replica holds the whole world, and 50,000 queries per second spreads over, say, 20 to 50 replicas at a few thousand queries per second each (measure on your stack).

**Storage and index.** The points are static, so durability and transactions matter again and an in-memory grid with TTLs is the wrong tool:

- **Postgres with PostGIS** (a GiST index on a geography column, `ST_DWithin` for the radius and `<->` for nearest-first ordering) handles the spatial part and the filters together, with read replicas for scale.
- Or a **search engine** with geo queries (OpenSearch or Elasticsearch `geo_distance`), which is the better fit once text search ("pizza near me", typo tolerance) and relevance scoring are part of the product ([Full-text search](info:full-text-search)).

**What changes in the query:**

- "Open now" depends on the restaurant's local time zone and hours: store hours as data and evaluate them at query time, or precompute an `open_now` flag every minute or so.
- Ranking mixes distance and rating, so "nearest 10" isn't enough: fetch a few hundred candidates within the radius, score them, return the top 20.
- Density varies wildly (Manhattan vs. rural areas), so start with a small radius and **expand** until there are enough candidates.

**Caching.** Popular areas and queries repeat, so cache results keyed by a coarse cell plus the filters for 30 to 60 seconds. With driver dispatch, caching was almost useless because positions changed every few seconds; here it absorbs a large share of the load ([Caching as a performance tool](info:caching-performance)).
