deep: true

---

# Nearby search

This is a deep dive: it applies the method from [The design conversation](info:design-conversation) to location queries, building on [indexes](info:indexes) and [partitioning](info:partitioning). You can skip it and continue with [A metrics and logging pipeline](info:metrics-pipeline).

Maps feel instant: you pan, you zoom, you tap "restaurants near me". Behind each of those is a query that sounds trivial and defeats ordinary indexes: **find the nearest N points to this latitude and longitude**. A B-tree orders values along one dimension. A location has two. The whole design question is how to turn "nearby" into something an index can answer.

We'll design the version with the hardest workload: **ride-hailing dispatch**, where a rider asks for a car and the system must find available drivers nearby while a million drivers report their positions every few seconds. "Restaurants near me" is the easy cousin: the points rarely move.

## Requirements

**Functional:**

- Drivers report their position continuously while online.
- Find available drivers within a radius of a rider, nearest first, filtered by attributes (vehicle type, available or not).
- Offer the ride to a driver; a driver can't accept two rides at once.

**Non-functional:**

- Nearby queries in well under 100 ms at the server.
- Position updates at very high volume, and they must never slow down queries.
- Positions accurate to a few hundred meters and a few seconds old: good enough for dispatch.
- Location is sensitive personal data: keep only what's needed, and protect it.

**Out of scope:** routing and maps themselves, pricing, payments.

## Estimates

| Quantity | Estimate |
|---|---|
| Online drivers at peak | 1 million |
| Position updates | 1M / 5 s = **200,000 updates/s** |
| Ride requests | 5 million per day ≈ **60/s** average, a few hundred per second in bursts |
| Live state | 1M drivers × ~100 B ≈ **100 MB** |
| Location trail (for disputes and analytics) | 200,000 × 50 B ≈ 10 MB/s ≈ **860 GB/day** |

The conclusion surprises people: this is a **write-heavy** system. Updates outnumber queries by more than a thousand to one. And each position is tiny and worthless after a few seconds, when a newer one replaces it. Live positions belong **in memory**, not in a disk-first database that would fsync 200,000 times a second for data nobody will read again. The durable trail is a separate, asynchronous stream.

## API

```text
Driver app (frequent, tiny):
  POST /v1/drivers/me/location   {"lat": 40.4168, "lon": -3.7038, "heading": 90, "ts": "..."}  -> 204

Dispatch (internal):
  GET  /v1/nearby?lat=40.4180&lon=-3.7020&radius_m=1000&limit=20&vehicle=standard
       -> 200 [{"driver_id": 17, "distance_m": 203}, ...]
  POST /v1/drivers/{id}/offer    {"ride_id": "r-881", "expires_in_s": 15}
       -> 200 offered | 409 driver no longer available
```

Position updates go over a long-lived connection in practice (a WebSocket or gRPC stream), batching several updates per message. The offer endpoint must be atomic; we'll come back to it.

## The core decision: turning 2D into 1D

Every spatial index divides the map into **cells** and gives each cell an id that an ordinary index (or hash map) can look up. Then "nearby" becomes "these few cells, then an exact distance check on the points inside them". The options differ in how they cut the map:

- **A fixed grid.** Cut the map into squares of, say, 1 km, and number them. Simplest of all, and it's what we'll measure below.
- **Geohash.** Interleave the bits of latitude and longitude into a string such as `ezjmgu`. Points sharing a prefix share a cell; a longer prefix is a smaller cell. Prefix search on a B-tree finds a cell. Redis GEO is built on this.
- **Quadtree.** Split a square into four when it holds too many points, recursively. Cells adapt to density: small downtown, large in the suburbs.
- **S2 and H3.** Hierarchical cell systems on the sphere (S2 uses squares projected from a cube, H3 uses hexagons). Uniform cell sizes, well-defined neighbors, several resolutions, and production-quality libraries. This is what large location systems use.
- **R-tree (PostGIS with a GiST index).** The database-native answer for arbitrary geometry, polygons and complex queries.

Whatever the cells, one rule always applies: **query the target cell and its neighbors**. A rider standing near a cell's edge is closer to drivers in the next cell than to most drivers in their own. With cells at least as large as the search radius, the target cell plus its 8 neighbors always covers the circle.

```warn header="Degrees aren't squares"
A grid of `floor(lat × 100), floor(lon × 100)` looks like 1.1 km cells, but a degree of longitude shrinks with latitude: in Madrid (40.4°N) it's 85 km, not 111 km, so those "1 km" cells are 0.85 km wide, and a 1 km radius no longer fits in 3 × 3 of them. Near the poles it gets far worse. Compute cells in a projection where distances are uniform (as below), or use S2 or H3, which handle this for you.
```

### Measured: why the cells matter

Here is the experiment. We loaded 500,000 drivers at uniformly random positions in a 50 km × 50 km square around Madrid into Postgres 18, and asked for the 10 nearest drivers within 1 km of a random rider position, 200 times. The cells are 1 km squares in a local projection: `cell_x = floor((lon - lon0) × km per degree of longitude)`, and similarly for `cell_y`.

```sql
CREATE TABLE drivers (id bigint PRIMARY KEY, lat float8, lon float8, cell_x int, cell_y int);
CREATE INDEX ON drivers (cell_x, cell_y);

-- 1. Scan every row and compute the distance (distance_m is a haversine SQL function)
SELECT id FROM drivers
WHERE distance_m(lat, lon, $1, $2) <= 1000
ORDER BY distance_m(lat, lon, $1, $2), id LIMIT 10;

-- 2. Read the rider's cell and its 8 neighbors, then filter exactly
SELECT id FROM drivers
WHERE cell_x BETWEEN $3 - 1 AND $3 + 1 AND cell_y BETWEEN $4 - 1 AND $4 + 1
  AND distance_m(lat, lon, $1, $2) <= 1000
ORDER BY distance_m(lat, lon, $1, $2), id LIMIT 10;
```

A typical run on a laptop (Apple M5, Postgres in Docker), with the full Java harness in the first task:

```
scan every row: p50   92.6 ms   p95  119.4 ms
9 grid cells  : p50    2.4 ms   p95    5.4 ms
results identical; average candidates per query: 1801
```

Both queries returned exactly the same drivers for all 200 riders. The cell query is about **40 times faster**, because it reads about 1,800 rows (9 cells of ~200 drivers) instead of 500,000. More important than the factor is how each one grows: the scan grows with the **total number of drivers**, while the cell query grows with the **density** around the rider.

That makes density the knob. Choose cells so a query touches tens to hundreds (low thousands at most) of candidates. With uniform drivers it's easy. Real cities aren't uniform: an airport at 7 pm may have 5,000 drivers in one square kilometer, and an outer suburb five. Fixed cells sized for the average are too big downtown and too small at the edges; that's the reason for quadtrees and multi-resolution systems such as H3.

## Data model

**Live state (in memory), sharded by cell:**

```text
cell_id   -> set of driver ids
driver_id -> {lat, lon, cell_id, status, vehicle_type, updated_at}
```

An update looks up the driver's old cell, moves the driver if the cell changed, overwrites the position and refreshes a TTL. A driver who hasn't reported for 30 seconds expires and disappears from searches, with no cleanup job.

Redis GEO gives you this structure ready-made. Under the hood it's a sorted set whose scores are geohashes:

```bash
redis-cli GEOADD drivers -3.7038 40.4168 driver:17 -3.6990 40.4200 driver:42 -3.7100 40.4100 driver:73
redis-cli GEOSEARCH drivers FROMLONLAT -3.7020 40.4180 BYRADIUS 1 km ASC COUNT 10 WITHDIST
```

```
driver:17
0.2027
driver:42
0.3377
```

(`driver:73` is 1.1 km away and correctly left out.) A single Redis node won't take 200,000 writes per second plus queries with headroom, so you shard by region and cell; at that point many teams write a small custom in-memory service instead, because it can also keep status and TTLs next to the position ([Redis](info:redis)).

**Driver state (durable):** `drivers(id, status, current_ride_id, offer_expires_at, version)` in a database. Status changes are rare (a few per ride) and must be correct, so they get a real transactional store.

**Location trail (durable, append-only):** a stream into object storage or a time-series store, for disputes ("the driver took a detour") and analytics.

## Architecture

![Nearby search architecture](nearby-search-architecture.svg)

- **The write path.** Driver apps send updates to a location gateway, which authenticates and batches them into a stream partitioned by cell ([Partitions and keys](info:partitions-keys)). Location-service shards consume the partitions for their cells. The same stream feeds the durable trail asynchronously, so the trail can lag or fail without affecting dispatch.
- **The read path (green).** A ride request reaches the dispatch service, which asks the location service for drivers in the rider's cell and its neighbors. Because shards own cells, a query touches one shard, or a few near a boundary.
- **Ranking.** Straight-line distance isn't the time it takes to arrive: a driver 300 m away across a river may be ten minutes away. Dispatch filters candidates (available, right vehicle), takes the nearest 10 to 20 and asks a routing service for real ETAs, which is expensive, so only for that short list.
- **The offer.** Dispatch offers the ride to the best driver with a 15-second expiry, and tries the next one if the driver declines or the offer times out.

## Deep dives

**The atomic offer.** Two riders' dispatches may pick the same driver at the same moment. The offer must be a conditional state change, so only one wins:

```sql
UPDATE drivers
SET status = 'offered', current_ride_id = $2, offer_expires_at = now() + interval '15 seconds'
WHERE id = $1 AND status = 'available';
```

One update changes a row; the other changes zero rows and moves on to its next candidate. An offer that expires returns the driver to `available` (a sweeper, or a check of `offer_expires_at` in the same condition). This is the lease idea from [Workers, leases and fencing](info:workers-leases) applied to a person.

**Hot spots.** Stadiums and airports pack thousands of drivers into a handful of cells. One shard gets all their updates and all the nearby queries. Use finer cells where it's dense (an adaptive structure, or a higher H3 resolution), split hot cells across shards, and for drivers queued at an airport, model the queue explicitly instead of searching it geometrically.

**Update rate vs. accuracy.** Every 5 seconds at city speed (10 m/s) means positions up to 50 m stale, which is plenty for dispatch. Send updates only when the driver has moved more than some distance or turned, and you cut traffic and battery use without losing accuracy. Confirm the exact position at offer time anyway.

**Boundaries, the antimeridian and the poles.** Neighbor computation must wrap at longitude ±180°, and cells near the poles get strange. Use a library (S2, H3) instead of writing this math yourself.

**Privacy.** A trail of positions reveals where someone lives and works. Keep the live state short-lived (TTL), limit trail retention, show riders a coarsened position until pickup, restrict who can query the trail, and delete on request ([Threat modeling](info:threat-modeling)).

**Multiple regions.** Partition by geography: each city or metro area is served from the region closest to it, and nothing about positions needs to cross regions.

## Failure modes

| Failure | Effect | Mitigation |
|---|---|---|
| A location shard dies | Its cells show no drivers | A replacement takes over the partitions; drivers reappear as they report within 5 seconds (no restore needed) |
| Stream backlog | Positions go stale | Alert on update age (now minus `updated_at`), not on queue length alone; drop stale updates rather than apply them late |
| Stale driver offered a ride | Offer goes unanswered | 15-second expiry, then the next candidate |
| Two dispatches pick one driver | Double booking | Conditional update: only one succeeds |
| Routing service slow | Dispatch latency rises | Timeout and fall back to straight-line distance |
| Trail store down | Disputes lack data later | The stream retains data; the trail catches up |

## Trade-offs

- **Cell size:** larger cells read more candidates; smaller cells need more cells per query and more cell moves per update.
- **Fixed grid or geohash vs. H3 or S2:** simple to build and explain vs. uniform cells and correct neighbors everywhere.
- **Memory-first vs. durable-first:** fast and disposable vs. safe and slow, for data that's stale in seconds.
- **Straight-line vs. ETA ranking:** cheap and wrong across rivers vs. accurate and expensive, so only for the short list.
- **Update frequency:** fresher positions vs. battery, bandwidth and 200,000 writes per second.

## In the interview

**The first five minutes.** Clarify: what moves (drivers or static places)? How many, how often do they report, what radius, how accurate? Then the numbers: 200,000 updates per second against about 60 queries per second, and 100 MB of live state. Say the conclusion: "this is write-heavy, ephemeral state: keep positions in memory, sharded by cell, and write the durable trail asynchronously."

**A 45-minute plan.** In minutes: requirements and the write-heavy numbers (0 to 5); API (5 to 8); turning 2D into cells, the core decision (8 to 18); the in-memory sharded grid and the architecture (18 to 26); deep dives on hot spots, dispatch atomicity and cell size (26 to 38); failure modes and trade-offs (38 to 43); questions (43 to 45).

**Three deep dives to expect:**

1. How do you find nearby points with an index? (Cells: grid, geohash, quadtree, H3; always the 9 neighbors; the measured 40x over a scan.)
2. What about dense areas? (Candidates per cell is the knob; adaptive cells; hot shards.)
3. How do you stop a driver getting two rides? (Conditional update with an expiry.)

**Trade-offs to name:** cell size vs. candidates, memory vs. durability, distance vs. ETA.

**Common mistakes:**

- Storing every position update in a relational table with a fsync per row.
- Querying only the rider's own cell and missing drivers just across the boundary.
- Treating latitude and longitude degrees as equal distances.
- Ranking by straight-line distance only, or calling the routing service for every candidate.

## Summary

- Location has two dimensions, so spatial indexes map the plane to cells (grid, geohash, quadtree, S2/H3, R-tree) and query a cell plus its neighbors, then filter by exact distance.
- In our run, 9 cells of 1 km read about 1,800 rows instead of 500,000 and were about 40 times faster than a scan; cost follows density, not the total number of points.
- Ride-hailing is write-heavy: 200,000 tiny, short-lived updates per second belong in an in-memory structure sharded by cell, with a TTL; the durable trail is asynchronous.
- Rank the nearest few by real ETA, and make the driver offer a conditional, expiring state change.
- Location is sensitive: short retention, coarse positions for others, strict access.
