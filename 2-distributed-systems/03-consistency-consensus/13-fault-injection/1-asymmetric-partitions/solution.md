In the chaos loop, draw from five cases instead of four, and add:

```java
            switch (c.sim.random.nextInt(5)) {
                // ... cases 0 to 2 as before
                case 3 -> {                              // one direction only: a hears nothing from b
                    int a = c.sim.random.nextInt(5), b = (a + 1 + c.sim.random.nextInt(4)) % 5;
                    c.net.block(b, a);
                    partitions[0]++;
                }
                default -> c.net.heal();
            }
```

`heal()` clears one-way blocks too, so nothing else changes. A typical campaign:

```
bug=none: 0 of 1000 seeds failed
bug=restriction: 270 of 300 seeds failed
```

Correct Raft stays safe, and the harness still catches the broken variant (90 percent of runs), so it hasn't been weakened.

With the new fault in the mix, the Figure 8 bug (no-op disabled) showed up in 2 of 1,000 seeds and the forgotten vote in 0 of 1,000: different seeds than before, same rarity.

What the leader experiences: its `AppendEntries` reach the follower, so the follower keeps resetting its election timer and stays quiet, but the replies never arrive. The leader's `matchIndex` for that follower stops advancing, and `inFlight` stays set until the next heartbeat resends. As long as a majority still answers, commits continue; the one-way follower just isn't counted. The reverse case is nastier: a follower that hears nothing from the leader but can reach everyone else times out, stands for election with a higher term, and disrupts a healthy leader again and again. That's the failure pre-vote and "ignore vote requests while you've recently heard from a leader" exist for.
