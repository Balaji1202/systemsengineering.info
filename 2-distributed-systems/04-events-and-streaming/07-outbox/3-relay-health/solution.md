```sql
SELECT coalesce(extract(epoch FROM now() - min(created_at)), 0) AS oldest_unpublished_seconds
  FROM outbox
 WHERE published_at IS NULL;
```

The partial index `outbox_unpublished` keeps this cheap. Export it as a gauge every 15 seconds or so, and alert when it stays above about a minute (or a few times your normal polling interval) for 5 minutes. Pair it with the **count** of unpublished rows to see how big the backlog is.

1. **Relay down**: the age grows steadily, one second per second, as soon as the next order arrives. The alert fires after its window.
2. **Kafka unreachable**: the same. Orders keep succeeding (that's the point of the outbox), and the backlog grows until Kafka returns.
3. **Traffic doubles, relay keeps up**: the count of unpublished rows may rise a little; the **age** stays near the polling interval. That's why age, not count, is the alerting signal: it measures delay, not volume.
4. **A stuck relay holding locks**: other relays skip the locked rows (`SKIP LOCKED`) and publish everything else, so the age of those specific rows grows while newer rows flow. The oldest-row age catches it; a count-based alert might not. The fix is a statement or transaction timeout on the relay's connection, so a stuck transaction is rolled back and its rows released.
