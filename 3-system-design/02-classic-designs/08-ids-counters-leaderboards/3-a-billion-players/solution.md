**What breaks.**

- **Memory per node.** At the measured ~24 bytes per member with tiny names, a billion members is ~24 GB, and realistic member names and overhead make it several times more. One sorted set on one Redis node is too big to hold, snapshot, fail over or rebuild comfortably.
- **Write rate.** 100,000 `ZINCRBY` per second on one key is about the limit of a single Redis thread, with no headroom.
- **Rebuild time.** Reloading a billion members after a failure takes a long time; ranks are unavailable meanwhile.

**Partition by score range.** Split the board into bands (`board:all:band-0` for scores 0 to 999, `band-1` for 1,000 to 4,999, and so on), chosen so each band holds a manageable number of players. Keep a small table of how many players each band holds, updated as players move between bands.

- A player's rank = (players in all higher bands) + (their rank within their own band, `ZREVRANK` on one band).
- A score update usually stays in the same band; crossing a band is a remove from one and an add to another, plus updating the counts.
- Bands live on different Redis nodes, so writes and memory spread out. The low bands, where most players sit, need finer splits.

(Partitioning by hash of player ID spreads load just as well but makes rank a scatter-gather over every shard.)

**What to tell product.** Exact ranks matter at the top, where players compete. For the long tail, show a **percentile** ("top 12%") computed from a histogram of scores, updated every minute. That needs a few kilobytes instead of a billion-member structure, and nobody can tell the difference between rank 512,331,048 and 512,331,112. Offer exact ranks for the top 100,000 (one sorted set) and percentiles below.
