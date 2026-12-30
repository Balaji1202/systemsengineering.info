**New numbers.**

| Quantity | Before | After |
|---|---|---|
| Writes | ~40/s avg, ~200/s peak | ~400/s avg, ~2,000/s peak |
| Reads | ~20,000/s peak | about the same plus 400/s from the new links |
| Links over 5 years | 6 billion | about 60 billion |
| Storage | 3 TB (9 TB replicated) | about 30 TB (90 TB replicated) |

**What changes first: storage and the key space, not throughput.**

- 2,000 inserts per second at peak is still within what one Postgres primary can sustain, though it no longer has much headroom; partitioning the table by code hash ([Partitioning](info:partitioning)) is now a plan, not a "later".
- 60 billion IDs still fit in the 40-bit range (1.1 trillion), so 7-character codes are fine. With random codes, the retry rate at 60 billion codes in 62^7 would be 60e9 / 3.5e12 ≈ 1.7% of inserts: still acceptable, but a scrambled counter avoids it entirely.
- 30 TB over five years is the real cost. These links are clicked once and then never again: give bulk links a **short expiry** (say 30 days) and delete them in batches. With expiry, the bulk customer's steady state is about one month of links, 1 billion × 500 B = 500 GB, instead of 30 TB.

**The cache changes too.** Bulk links are read once, shortly after creation. Caching them on read would evict genuinely hot links for nothing. Either write-through new bulk links into the cache with a TTL of a few minutes, or don't cache them at all and let them hit a replica (400 reads/s is easy).

**ID allocation.** At 2,000 inserts per second, reserving blocks of 1,000 IDs means two sequence calls per second per busy server: fine. Bigger blocks (10,000) cut it further at the cost of larger gaps after a restart, which don't matter for codes.

The general lesson from [Estimation](info:estimation): a 10x change rarely breaks the component you'd guess. Here the redirect path didn't notice; retention did.
