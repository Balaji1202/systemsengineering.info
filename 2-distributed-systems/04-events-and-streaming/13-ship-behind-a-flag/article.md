# Shipping an event-driven change behind a flag

Big changes ship safely in small steps: a short design doc so reviewers can object before anything is built, a thin slice behind a feature flag, dashboards, then 1 percent of users, 10, 50, 100. Moving a flow onto events deserves that discipline with higher stakes: a pipeline that moves data between systems can corrupt a lot of it very quickly, and its failures are **invisible by default**. A stuck consumer throws no errors and gets no complaints until the damage is done.

This article walks one change from design to full rollout, using the pieces of this chapter. The running example: an order service that generates the invoice PDF **synchronously** during checkout, making customers wait. We'll move invoicing to an event consumer.

## Start with a design document

Write it before the code, one to three pages; [Design documents](info:design-docs) covers the general shape. For an event-driven change, these sections carry most of the weight:

1. **Goal and baseline.** One number that should move, measured now. "Checkout p99 is 1.4 s, of which invoice generation is about 900 ms; target: under 500 ms."
2. **Non-goals.** "Not changing the invoice format. Not moving refunds."
3. **The contract.** Event name, fields, key, topic, owner, producers and consumers, compatibility mode ([Event schemas](info:event-schemas)). Here: `order.placed`, keyed by order id, owned by the order team.
4. **Data flow.** A diagram from the user's click to the final effect, marking every write, every publish and every place a process can die.
5. **Delivery semantics.** At-least-once via the [outbox](info:outbox); the invoicing consumer deduplicates by event id; one invoice per order enforced by a unique key.
6. **Failure modes.** A table, one row per component and crash point: what happens, how it's detected, how it recovers. Include the broker down, the consumer down, the consumer slow, a poison message, a duplicate delivery and a stuck relay.
7. **Consistency for users.** What the customer sees between "order placed" and "invoice ready", and how the UI handles it. A clear "your invoice is being prepared" beats a broken download link.
8. **Rollout and rollback.** The flag, the steps, what's watched, and how to turn it off.
9. **Observability.** Metrics, alerts and dashboards (below).
10. **Capacity.** Events per second at peak, event size, partitions, consumers ([Consumer groups](info:consumer-groups)).
11. **Alternatives.** Including "do nothing" and the simpler synchronous fix: could invoice generation just be made faster?

The questions a good reviewer will ask, so answer them in the document first:

- What happens if the consumer is down for an hour? A day? Does the topic's retention cover it?
- What happens if the same event arrives twice? Out of order?
- How do you know it's working, and which alert fires when it isn't?
- How do you roll back, and what happens to events already published?
- What does the user see during the delay?

## The thinnest vertical slice

Build the **smallest complete path** through the whole design, for one event type and one consumer, deployable to production **dark**: flag off for everyone, old path untouched.

![The slice behind a flag](ship-behind-a-flag-slice.svg)

Build it in this order, deploying each step:

1. **Schema and tables first**: the event schema, the outbox table and its partial index. On a large existing table, create indexes concurrently.
2. **The producer side**: write the outbox row in the same transaction as the order, **only when the flag is on** for this order. Flag off, nothing changes.
3. **The relay.** With an empty outbox it does nothing, which makes it safe to deploy early.
4. **The consumer**, idempotent from its first line, in **shadow mode**: it computes the invoice it *would* create, compares it with the one the old path created, logs differences, and has no effect.
5. **Fix the differences** shadow mode found, using real traffic, before the new path can affect anyone.
6. **Turn the effect on** for your own account, then your team's.

## The flag

A rollout flag must give each user a **stable** answer: the same user in or out on every request, and users who are in at 10 percent still in at 50 percent. Hash the user id together with the flag's name into a bucket from 0 to 99, and compare with the percentage:

```java
import java.nio.charset.StandardCharsets;
import java.util.zip.CRC32;

public class Rollout {
    // A user's bucket, 0..99, stable for a given flag
    static int bucket(String flag, long userId) {
        var crc = new CRC32();
        crc.update((flag + ":" + userId).getBytes(StandardCharsets.UTF_8));
        return (int) (crc.getValue() % 100);
    }

    static boolean enabled(String flag, long userId, int percent) {
        return bucket(flag, userId) < percent;
    }

    public static void main(String[] args) {
        String flag = "async-invoices";
        int at10 = 0, at50 = 0, leftWhenRaised = 0;
        for (long user = 1; user <= 100_000; user++) {
            boolean ten = enabled(flag, user, 10), fifty = enabled(flag, user, 50);
            if (ten) at10++;
            if (fifty) at50++;
            if (ten && !fifty) leftWhenRaised++;
        }
        System.out.printf("10%%: %d users, 50%%: %d users, dropped out when raised: %d%n", at10, at50, leftWhenRaised);
        System.out.println("user 4821 at 10%: " + enabled(flag, 4821, 10) + ", again: " + enabled(flag, 4821, 10));
    }
}
```

```
10%: 9965 users, 50%: 50248 users, dropped out when raised: 0
user 4821 at 10%: false, again: false
```

About 10 and 50 percent, and nobody who was in at 10 percent drops out at 50: the buckets below 10 are a subset of the buckets below 50. Including the flag's name in the hash gives each flag a different 10 percent, so the same unlucky users aren't the first to try every new feature. Feature-flag services do essentially this; [Deployment strategies](info:deployment-strategies) compares flags with canaries and blue-green deploys.

Three rules for flags on event-driven changes:

- **Default off**, and the old path stays exactly as it was whenever the flag is off.
- **A kill switch** that turns the new path off without a deploy.
- **The flag must cover the consumer too.** Turning off the producer stops new events, not the ones already in the topic. Decide up front what the consumer does with them: apply them, or pause and keep them. If the flag only guards the producer, "rollback" leaves effects flowing.

Remove the flag after the full rollout; a stale flag is a hidden second code path.

## Dead letters

Sooner or later a message arrives that can never be processed: malformed data, a missing field ([Event schemas](info:event-schemas)), a bug. [Message queues](info:message-queues) introduced the fix, a **dead-letter queue**. On Kafka it matters even more: a consumer that retries a poison message forever never commits past it, so **every later record in that partition waits behind it**. After a few attempts, park the record on a **dead-letter topic** with the error and where it came from, commit past it, and alert:

```java
for (var r : batch) {
    for (int attempt = 1; ; attempt++) {
        try {
            process(r);
            break;
        } catch (Exception e) {
            if (attempt < MAX_ATTEMPTS) continue;          // real code backs off here
            var dead = new ProducerRecord<>(DLQ, r.key(), r.value());
            dead.headers().add("error", e.toString().getBytes(StandardCharsets.UTF_8));
            dead.headers().add("source", (r.topic() + "/" + r.partition() + "/" + r.offset())
                    .getBytes(StandardCharsets.UTF_8));
            producer.send(dead).get();                    // parked, durably
            System.out.println("dead-lettered order " + r.key() + ": " + e.getMessage());
            break;
        }
    }
    consumer.commitSync(Map.of(new TopicPartition(r.topic(), r.partition()),
            new OffsetAndMetadata(r.offset() + 1)));       // move past it either way
}
```

With three invoice requests where the middle one has a malformed amount (`"12,900"`), `process` parses the amount and prints the invoice:

```
invoiced order 4821: 12900 cents
dead-lettered order 4822: For input string: "12,900"
invoiced order 4823: 4500 cents
```

Order 4823 wasn't held up. Three Kafka-specific cautions:

- **Wait for the dead-letter `send` to be acknowledged** before committing past the record, or a crash between them loses it.
- **Only dead-letter errors that retrying won't fix.** A database outage is not a bad message; pause the consumer instead, and retry with backoff as in [Reliability patterns](info:reliability-patterns).
- **Skipping a record breaks per-key order** for that key, so consumers of ordered streams may need to park every later event for the same key too.

Someone investigates the dead letters, fixes the cause, and **replays** them into the main topic.

## Backfills

If the consumer needs history, such as invoices for orders placed before the change, run a **backfill** that writes outbox rows for old orders in the same format, in small batches with pauses, through the same relay and consumer. Going through the real pipeline tests it; idempotent consumers make a re-run harmless. Watch the database and broker load while it runs.

## Metrics and alerts

Instrument the slice before anyone but you is on it.

**Relay and outbox**: age of the oldest unpublished row (the best single health signal), unpublished count, publish errors.

**Consumer**: lag and time lag per partition ([Consumer groups](info:consumer-groups)), processing time, errors by type, dead letters, duplicates skipped (a rising count points upstream), rebalances.

**End to end**: time from the user's action to the final effect, as percentiles: the event's `occurred_at` to "invoice stored". This is the number the product cares about.

**Reconciliation**: a scheduled query that compares source and result, such as "orders older than 10 minutes with no invoice". It catches what no technical metric can: every dashboard green while events are silently lost. The [outbox](info:outbox) stress test's invariant check, run in production.

| Alert | Condition (example) | Catches |
|---|---|---|
| Outbox stuck | oldest unpublished row older than 60 s for 5 minutes | Relay down, broker unreachable |
| Falling behind | time lag above 120 s for 10 minutes | Too little capacity, a slow dependency |
| Consumer stuck | nothing processed for 5 minutes while lag is above zero | A hung consumer, a poison pill |
| Dead letters | dead-letter count increased | Bad data or a bug |
| Reconciliation | mismatches above zero for 15 minutes | Silent inconsistency |
| End-to-end latency | p99 above target for 10 minutes | Users feel the delay |

Each alert needs an owner and a runbook ([Runbooks and on-call](info:runbooks-on-call)); [SLOs](info:slos) shows how to turn the latency target into an error budget.

## A game day

Alerts you've never seen fire are hypotheses. A **game day** tests them: in a safe environment, with the flag on for test users, cause each failure on purpose, one at a time, and record what you expected, what you saw, how long detection took, and how long recovery took.

1. **Stop the consumer for 10 minutes.** Does the time-lag alert fire when expected? How long does it take to catch up?
2. **Stop the relay.** Does the outbox-age alert fire? When it restarts, do events flow without duplicate effects?
3. **Publish a poison message.** Does it reach the dead-letter topic, does the alert fire, does the partition continue? Can you replay it after a fix?
4. **Kill the consumer mid-batch.** Is every effect applied exactly once?
5. **Replay a range of offsets** on purpose. Effects must not double.
6. **Stop Kafka.** Checkout must keep working, because orders and their events go to Postgres; when Kafka returns, how fast does the backlog drain?
7. **Slow the consumer down.** Does time lag grow and alert, and what does the customer see while the invoice is late?

The table you fill in is the most convincing evidence you can give a reviewer that the design works.

## Gradual rollout

Write the plan down before starting, get it reviewed, and hold each step long enough to see daily patterns: peak hours, nightly batch jobs, month-end.

| Step | Exposure | Hold | Move on when | Abort if |
|---|---|---|---|---|
| 0 | Shadow mode, no effects | 2 days | New and old results match on at least 99.9% of orders | Unexplained mismatches |
| 1 | Internal users | 1 day | No errors; end-to-end p99 within target | Any inconsistency |
| 2 | 1% | 1 day | Errors, lag, dead letters, latency all within bounds | Any alert nobody understands |
| 3 | 10% | 1 day | Same, and reconciliation clean | As above |
| 4 | 50% | 2 days | Same, and broker and database load fine | As above |
| 5 | 100% | 1 week | Same; then remove the old path | |

Compare the flagged group with the **unflagged** group on the same dashboard at the same time, not with yesterday: traffic varies by hour and weekday, and only a concurrent control separates your change from that variation.

**Abort and rollback**, rehearsed in staging before step 1:

1. Turn the flag off: new orders take the old path.
2. Decide what happens to events already in the topic: let the consumer drain them, or pause it and keep them.
3. Repair what the bad window produced. Because the events are in a log and the consumer is idempotent, you can often fix the consumer and **replay** from an earlier offset.
4. Write a short note about what happened, even for a near miss.

Keep the old code path until the new one has run at 100 percent through a full business cycle. At the end, report before and after: checkout p99, time from order to invoice (which went from zero to a median of some seconds, an honest cost), error rate, incidents, and the new things you now operate: a relay, a topic, a consumer and their alerts.

## What goes wrong

- **A design without a failure-mode table** or a rollback plan.
- **Building every layer before testing any end to end.**
- **A flag that covers the producer but not the consumer.**
- **No shadow mode**, so the first comparison happens with real effects.
- **No dead-letter path**, so one bad record stalls a partition.
- **Alerts never tested**, and no reconciliation, so silent loss lives for months.
- **Holds too short** to see daily patterns, or comparisons with yesterday instead of a control group.
- **Removing the old path too early.**

## Summary

- Design first: the contract, the data flow with crash points, delivery semantics, a failure-mode table, what users see, rollout and observability.
- Ship the thinnest end-to-end slice dark, then in shadow mode, then for yourself.
- Use stable, hash-based flag buckets, a kill switch, and a flag that covers the consumer and events already published.
- Park unprocessable records on a dead-letter topic, commit past them, alert, and replay after a fix.
- Watch outbox age, lag and time lag, dead letters, end-to-end latency and a reconciliation check, and prove the alerts work with a game day.
- Roll out in steps with written abort criteria, against a concurrent control group, and keep the old path until a full business cycle has passed.
