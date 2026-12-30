A write needs `w` live replicas and a read needs `r`, so with `f` replicas down, writes work if `w ≤ n − f` and reads work if `r ≤ n − f`.

**n = 3:** pairs with w + r > 3 are (1,3), (2,2), (2,3), (3,1), (3,2), (3,3).

- One replica down (2 left): only **(2,2)** keeps both working.
- Two down (1 left): none. (1,3) keeps writes working but not reads; (3,1) the reverse.

**n = 5:** pairs with w + r > 5 are every (w, r) with w + r ≥ 6: (1,5), (2,4), (2,5), (3,3), (3,4), (3,5), (4,2), (4,3), (4,4), (4,5), (5,1), (5,2), ..., (5,5).

- One down (4 left): (2,4), (3,3), (4,2), and (3,4), (4,3), (4,4).
- Two down (3 left): only **(3,3)**.

**95% reads, n = 5:** a small `r` makes reads cheap: (4,2) reads from just two replicas, so reads are fast and the read path tolerates three failures. The cost is on writes: each write waits for four replicas, so writes are slower (the fourth-fastest replica sets the latency) and fail if two replicas are down. If write availability matters, (3,3) is the balanced choice; it tolerates two failures for both.
