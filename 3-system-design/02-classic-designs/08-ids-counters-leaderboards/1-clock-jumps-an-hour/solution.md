**1. Unique, but frozen in time.** Every call sees `now < lastMillis` and uses `lastMillis` instead. The sequence counts up to 4,096 and then borrows the next millisecond, so the generator's timestamp creeps forward only as fast as it issues IDs: at 1,000 IDs per second, it advances by a millisecond every 4 seconds. IDs stay unique and increasing on this node, but their timestamps are stuck about an hour in the "future" relative to the wall clock, while other nodes' IDs carry correct times. Sorting by ID no longer matches creation order across nodes for that hour. Usually tolerable; it's "roughly time-ordered" after all.

**2. Duplicates.** After a restart, `lastMillis` starts at `-1`. The wall clock is an hour behind the timestamps this node already used, so for the next hour it issues timestamps it has issued before, with the same node ID and sequence numbers starting from 0. That's exactly the duplicate case the guard was meant to prevent; the guard only lives in memory.

**3. A better policy.**

- **Persist a high-water mark.** Every few seconds, store `lastMillis + margin` (say 10 seconds ahead) in the node's lease row. On startup, refuse to issue IDs until the wall clock passes the stored value. That protects restarts.
- **Small steps (up to about a second):** keep the current behavior, hold the last timestamp. NTP slews small corrections anyway, and this covers the rest.
- **Large steps (more than a second or so):** stop issuing, log loudly, alert, and fail health checks so the load balancer takes the node out of rotation. Other nodes keep issuing IDs; an hour of bad timestamps on one node isn't worth it.
- **Monitor clock offset** on every host and alert well before it matters ([Clocks](info:clocks)).

The general lesson: in-memory guards protect a running process; anything that must survive a restart has to be written down.
