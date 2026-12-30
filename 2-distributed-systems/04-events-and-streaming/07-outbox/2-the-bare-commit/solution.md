```bash
java -cp "lib/*" -Dorg.slf4j.simpleLogger.defaultLogLevel=warn OutboxDemo.java buggy
```

A typical run:

```
crashes injected: {consumer.afterDbCommit=2, consumer.beforeDbCommit=3, relay.afterPublish=44, relay.beforePublish=16}
delivered 131, applied 96, skipped as duplicates 32
sum(orders) = 99491, sum(customer_totals) = 10155, match = false
processed_events: 96 rows; unpublished outbox rows: 0; took 66.6 s
```

All 1,000 events reached Kafka, but the consumer applied 96. After its first few crashes, the group's committed offsets were already at the end of each partition, so the restarted consumer had nothing to read. The program only stopped because of its 60-second timeout.

A test with a few orders usually gets **one record per poll**: the consumer is fast enough that each poll returns whatever single record just arrived. Then "the position after the last record returned by `poll`" and "the offset after this record" are the same number, and the bug is invisible. It appears only when a poll returns several records **and** a crash lands in the middle of them. That needs volume and random crashes together, which is why an end-to-end invariant ("the totals must match the orders table") under a randomized stress test is worth more than many hand-written single-crash tests.

For the review checklist:

- Is `enable.auto.commit` off?
- Does every `commitSync` / `commitAsync` commit **explicit offsets** for records whose effects are already durable? A no-argument commit inside a loop over a batch is a red flag.
- Is the offset committed **after** the database commit, never before?
