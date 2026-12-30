**Split the read path into stages:**

1. **Candidate generation.** The existing merge (precomputed list plus pulled big accounts) produces the most recent few hundred post ids. Add other sources if needed (posts liked by friends, for example).
2. **Feature lookup.** For each candidate: author affinity (how often this reader interacts with the author), age, engagement counts. These come from precomputed stores; fetch them in one batch.
3. **Scoring.** Score the batch, about 40 ms for 500 candidates.
4. **Hydrate the top 20** and return.

Budget: candidate generation ~20 to 50 ms, features ~20 to 50 ms, scoring ~40 ms, hydration ~20 ms: about 150 ms, leaving headroom for the tail. The candidate count is the knob: more candidates find better posts but cost linearly in features and scoring.

**Pagination changes.** A cursor of "older than post X" no longer works, because the order isn't by time. Common approach: rank once per session, store the ranked list of ids for this user (in Redis, with a TTL of, say, 30 minutes), and return a cursor that's an **index into that stored list**. Scrolling reads further down the same frozen ranking, so items don't jump around or repeat. A pull-to-refresh starts a new session and a new ranking.

**Fallback.** If the ranker times out or fails, return the chronological merge. A slightly worse feed beats an error page, which is the same "degrade, don't fail" rule as everywhere else in this design.
