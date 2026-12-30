**Why not rebuild everything every minute?** The full build aggregates weeks of logs over 50 million queries and produces gigabytes. Doing that every minute is expensive, and shipping a multi-GB snapshot to every server every minute is worse. Most of the vocabulary doesn't change minute to minute anyway.

**Split by speed.**

- Keep the full snapshot, rebuilt every few hours.
- Add a **trending index**: a small job consumes search events from the queue and keeps counts per query over a short sliding window (say 10 minutes). (To go further, [Streaming aggregation](info:streaming-aggregation) builds such a job.) Every 30 to 60 seconds it emits the queries whose short-window rate is far above their long-term rate (for example, 20 times their usual hourly average), with a boosted score.
- The trending set is small (thousands of queries), so it's cheap to push to every server, or for servers to poll.
- At query time, the service looks up the prefix in both structures and merges the two top-k lists by score.

**The new risk: manipulation and mistakes go live in a minute.** Nobody has time to review a trending term before it's shown. Contain it:

- Require a minimum number of **unique users** (not searches) and several distinct networks before a term can trend.
- Run the same blocklist and safety classifier as the full build, on the trending path.
- A **kill switch**: operators can remove a single term from the trending index, and the removal propagates within one cycle.
- Cap how many trending items can enter one list (say 2 of the 10), so a poisoned trending index can't take over every suggestion.
- Monitor: alert when a term's rank jumps from nothing to the top 3 of a short prefix, so a human looks quickly.
