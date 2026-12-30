1. **Survives.** Hardware, independent: the load balancer stops sending traffic to the dead instance. More instances help.
2. **Doesn't survive** for those orders. Software, correlated: all three instances run the same build, so all three crash. More instances don't help. A canary deploy (one instance first, watch errors) would have limited the blast radius.
3. **Doesn't survive.** Hardware, but correlated by location: everything is in one zone. Redundancy helps only if it's spread across zones.
4. **Doesn't survive, and the replica doesn't save you**: it replays the delete within milliseconds. Human fault. The defenses are design: restricted production access, reviewed scripts, and a tested point-in-time backup.
5. **Survives, slowly.** Every request misses the cache and goes to Postgres, which may struggle under the sudden load. It's an operational fault (often human-triggered). See [surviving a Redis outage](info:redis-outage).
