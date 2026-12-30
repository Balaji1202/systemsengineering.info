A checklist (yours will differ; what matters is that every question can be answered with a fact or a number):

**Failure**
- What happens when each component is slow? Gone? Does the work twice?
- Which faults are independent, and which are correlated (same build, same zone, same config)?
- What does failover lose, and who decided that's acceptable?

**Load**
- What are the load parameters, and which one dominates? What's the worst case (largest customer, hottest key)?
- What are p50 and p99 at peak, and how many calls does one user action fan out to?

**Data**
- Where does each piece of state live, and which copy is the source of truth?
- Which reads may be stale, and which must read your own writes?
- How is data partitioned, and which queries don't include the partition key?
- How do formats and schemas change without breaking old readers and writers?

**Operations**
- How do we know it's working (metrics, lag, alerts)? How do we roll back?
- What happens after a restart with cold caches?
- Has the failover or restore ever been tested?

**Cost and simplicity**
- Do we need this component? What did the measurement say?
- Is there an ADR for each important decision, with a "revisit when" condition?

**Applied to the design:**

- *Failure:* asynchronous replication means a failover can lose acknowledged orders. Is that acceptable for orders? Probably not: use a synchronous replica (with `ANY 1` of two) or accept and reconcile. Who fences the old primary?
- *Data:* the order-history page reads from the replica, so the order a customer just placed may be missing from it. Read-your-writes is needed for at least that user, for a short window ([read consistency](info:read-consistency)).
- *Load and failure:* `hash(orderId) % 3` means adding a fourth Redis node remaps about three quarters of the keys, and the cache misses all land on the primary at once. Use consistent hashing (or Redis Cluster's hash slots).
- *Data:* is Redis a cache (rebuildable from Postgres) or a source of truth for the events? If it's a cache, what happens to the primary's load during a Redis outage ([surviving a Redis outage](info:redis-outage))?
- *Operations:* is replication lag monitored and alerted? Is there an ADR saying why Redis is needed at all, with measurements?
