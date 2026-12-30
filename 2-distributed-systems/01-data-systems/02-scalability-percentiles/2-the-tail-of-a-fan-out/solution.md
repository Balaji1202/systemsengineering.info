1. 1 − 0.99⁴⁰ ≈ 1 − 0.669 = **33%**. One search in three.
2. 1 − 0.999⁴⁰ ≈ 1 − 0.961 = **3.9%**.
3. They need 1 − qⁿ < 0.05 with n = 40, so q > 0.95^(1/40) ≈ 0.99872. The shards' **p99.9** (q = 0.999) is good enough, since 3.9% < 5%; their p99 is not.

So with a fan-out of 40, the shards' p99.9 is what users experience as a page's p95. That's the reason services behind a fan-out are held to stricter percentiles than user-facing pages.
