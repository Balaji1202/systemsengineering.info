1. The chance of missing it in one run is 0.997, so in 100 runs it's 0.997^100 ≈ 0.74. You see it at least once with probability about **26 percent**. Three out of four times, a 100-seed campaign says "all green".
2. Solve 0.997^n ≤ 0.05: n ≥ ln(0.05) / ln(0.997) ≈ 2.996 / 0.003 ≈ **about 1,000 seeds**. (The "rule of three" says the same thing backwards: if an event has probability p, you need about 3/p trials to see it with 95 percent confidence.)
3. Zero failures in 2,000 runs means, with 95 percent confidence, the probability per run is below about **3 / 2,000 = 0.15 percent**. It does **not** mean the bug can't happen. In fact we know it can: the hand-built Figure 8 test shows the interleaving exists. Random testing put an upper bound on how often our fault mix produces it, nothing more.

That's the honest way to report a campaign: "N runs with this fault mix, no failures, so the rate is below 3/N", together with a list of what the faults and checks can't reach.
