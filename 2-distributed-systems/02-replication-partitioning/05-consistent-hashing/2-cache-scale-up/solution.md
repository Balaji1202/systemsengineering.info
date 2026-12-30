At a 95% hit rate, 2,000 database queries per second means the cache serves 40,000 requests per second (5% of 40,000 = 2,000).

**`hash % N`:** about 80% of keys now map to a different server, where they aren't cached. Right after the change, the hit rate drops to roughly 95% × 20% = 19%, so about 81% of 40,000 = **32,000 queries per second** hit the database: over five times its capacity. The database slows down, requests time out and retry, and the cache refills slowly because the database can't answer. This is how "adding capacity" causes an outage.

**Consistent hashing:** about 20% of keys move (to the new server). The hit rate drops to about 95% × 80% = 76%, so about 24% of 40,000 = **9,600 queries per second**: still above the database's 6,000 capacity for a while, until the new server's share is warm. Better, but not free.

So even with consistent hashing, add cache capacity before you need it, at a quiet time, and consider warming the new node (copying the keys it will own from their old servers) before it takes traffic. Request coalescing in front of the database (one load per missing key, not one per request) limits the damage in both cases.
