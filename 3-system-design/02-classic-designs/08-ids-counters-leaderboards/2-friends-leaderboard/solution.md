**A sorted set per player is fan-out on write.** Every time a player scores, you'd update the sorted set of each of their friends: up to 500 writes per score update, 10,000 updates per second at peak, so up to millions of Redis writes per second. And every friendship change means adding or removing a member in two sets. That's the [news feed](info:news-feed) problem again, for a list that's cheap to build on demand.

**Compute it on request instead.** The friend list is small and bounded:

1. Load the player's friend IDs (from the social graph store, or cached).
2. Fetch all their scores in one round trip: `ZMSCORE board:season-12 p17 p23 p42 ...` (one command, up to 501 members).
3. Sort the up to 501 results in the API and return the ranks.

Cost per request: one Redis command touching a few hundred members, well under a millisecond, plus sorting 500 numbers. At 5,000 requests per second that's easy for a couple of Redis replicas.

**Cache** the computed friends leaderboard per player for 30 to 60 seconds if players reload it often. Slight staleness is fine for a friends list.

**When would per-player sets make sense?** If friend lists were huge (thousands) and the friends view were read far more than scores change. Here neither is true, so reading is cheaper than maintaining.
