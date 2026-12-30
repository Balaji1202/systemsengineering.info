A typical run:

```
cold:                 errors   0.0%  p50    0 ms  p99    79 ms  DB queries/s   71
cold coalesce:        errors   0.0%  p50    0 ms  p99    61 ms  DB queries/s   69
cold local coalesce:  errors   0.0%  p50    0 ms  p99    54 ms  DB queries/s   68
```

Nothing like `down`. In the drill, each key is loaded once and then served from Redis for 60 seconds. There are only 1,010 keys: the 10 hot keys are loaded in the first few milliseconds, and the cold ones trickle in as they're first requested, about 70 per second, well within the database's 200. The empty cache fills faster than it can hurt.

It's as bad as `down`, or worse, when the keyspace is large and every key is requested often: millions of product pages, each with steady traffic, or per-user data for every active user. Then the database must rebuild a large part of the cache before the hit ratio recovers, while full traffic keeps arriving. A restart also tends to make many keys expire together later, since they were all written in the same minute, unless their TTLs have jitter.

What to do:

- **Warm the cache** before sending traffic: load the hottest keys from the database (or from a snapshot) first, then let traffic in.
- **Ramp traffic up** gradually after a restart instead of all at once.
- **Persist the cache** (RDB snapshots are enough for a cache) or run a replica, so a restart isn't empty in the first place. See [Redis](info:redis).
- Keep **coalescing and jittered TTLs**, so the refill doesn't turn into stampedes.
