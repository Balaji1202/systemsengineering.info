# A notification system

Everyone has seen notifications fail from the user's side: the same notification twice, a "your code is 481516" text that arrives ten minutes late, a newsletter that keeps coming after you unsubscribed.

The backend that decides **who gets what, when, and through which channel** is a queueing, idempotency and rate-limiting problem. Earlier chapters built every tool it needs; this design is about putting them in the right order.

## Requirements

**Functional:**

- Send through mobile and web push, email, SMS and an in-app inbox.
- Triggered by events ("order shipped"), schedules ("weekly digest, 9 am local time") and campaigns ("spring sale, to 50 million users").
- User preferences: channels, topics, quiet hours, frequency caps, and unsubscribes.
- Templates with localization; delivery tracking.

**Non-functional:**

- **At-least-once delivery with deduplication**: nothing silently lost, no visible duplicates.
- **Priorities**: a login code within seconds, a newsletter within hours.
- **Rate limits** per user and per provider.
- Opt-outs honored immediately. For marketing messages, that's a legal requirement in most countries, not a feature.
- Campaign bursts of millions of messages without delaying anything urgent.

## Estimates

Assume 100 million users receiving 5 notifications a day on average:

| Quantity | Estimate |
|---|---|
| Average | 500 million/day ≈ **5,800/s** |
| Campaign burst | 50 million users in 10 minutes ≈ **83,000/s** |
| Delivery records | 500M/day × ~200 B ≈ 100 GB/day |
| SMS cost | at a few cents each, a million SMS a day is tens of thousands of dollars |

Two conclusions. The **burst**, not the average, sizes the pipeline, and it must not delay urgent messages. And external **providers** (Apple's APNs, Google's FCM, email and SMS gateways) set the real ceiling: they rate-limit you, they fail, and some of them charge per message. Cost control is a requirement here, not an optimization.

## API

Internal services call one endpoint; everything after it is asynchronous:

```text
POST /v1/notifications
Idempotency-Key: order-shipped:A-10234:user-17
{"user_id": 17, "template": "order_shipped", "data": {"order": "A-10234"},
 "priority": "transactional", "channels": ["push", "email"]}
-> 202 {"notification_id": "n_8812", "status": "accepted"}

GET  /v1/users/17/inbox?cursor=...       -> the in-app inbox
PUT  /v1/users/17/preferences            -> channels, topics, quiet hours
POST /v1/providers/{name}/webhook        -> delivery receipts from providers
```

`202 Accepted` means "durably queued", not "delivered". The caller doesn't wait for Apple or an SMS gateway. In practice the order service shouldn't even call this synchronously: it writes the event to its [outbox](info:outbox) in the same transaction as the order change, and a relay delivers it. Then "the order shipped" and "a notification was requested" can never disagree.

## The core decision: a pipeline with priority lanes and idempotent sends

Everything after intake is a queue-driven pipeline ([Message queues](info:message-queues)). Two decisions shape it.

**1. Separate lanes per priority.** If login codes and a 50-million-message campaign share one queue, the code waits behind the campaign: head-of-line blocking. Give each class its own queue (transactional, promotional) and **reserve worker capacity** for the transactional lane, so it never competes for workers with a campaign. The campaign lane is throttled on purpose; nobody notices a newsletter arriving at 9:07 instead of 9:00.

**2. Make every send idempotent.** Each notification carries an idempotency key built from the business event: `order-shipped:A-10234:user-17`. Upstream retries and duplicate events produce the same key. Before calling a provider, the worker claims `(key, channel)` in a table with a primary key:

```sql
CREATE TABLE deliveries (
    idem_key     text NOT NULL,
    channel      text NOT NULL,
    status       text NOT NULL DEFAULT 'sending',
    provider_id  text,
    attempts     int  NOT NULL DEFAULT 0,
    updated_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (idem_key, channel)
);

INSERT INTO deliveries (idem_key, channel)
VALUES ('order-shipped:A-10234:user-17', 'push')
ON CONFLICT DO NOTHING;
```

Run the insert twice and the second one reports `INSERT 0 0`: the worker sees it didn't claim the row and skips the send.

```warn header="The crash window"
A worker that sends and then crashes before marking the row `sent` leaves the key in `sending`. When the message is retried, should it send again? If it does, the user may get a duplicate; if it doesn't, the message may be lost. There's no way to close this gap on your side alone. Use the provider's own idempotency key where it has one (pass yours along, so the provider drops the duplicate); where it doesn't, retry rows stuck in `sending` after a timeout and accept a rare duplicate. For a login code, a duplicate is harmless; for "you've been charged", be more careful. [Reliability patterns](info:reliability-patterns) and [Delivery semantics](info:delivery-semantics) explain why this window can't be closed in general.
```

## Data model

```text
notifications  (id, user_id, template, data, priority, idem_key UNIQUE, created_at)
deliveries     (idem_key, channel) PK, status, provider_id, attempts, updated_at
preferences    (user_id, category, channel, enabled, quiet_hours, timezone, updated_at)
consents       (user_id, category, granted, source, recorded_at)    -- append-only audit trail
device_tokens  (user_id, platform, token, last_seen, valid)
scheduled      (id, user_id, send_at, payload, claimed)
inbox          (user_id, notification_id, created_at, read_at)
```

`consents` is append-only: you must be able to show who opted in or out, when, and how. `device_tokens` changes constantly, since apps get reinstalled and tokens expire.

## Architecture

![Notification system architecture](notifications-architecture.svg)

1. **Intake.** Events arrive from outboxes and from the scheduler. The **notification service** validates, checks preferences and consent, applies per-user frequency caps, deduplicates by idempotency key, picks channels, renders the template in the user's language, and enqueues one message per channel on the right lane.
2. **Channel workers** consume both lanes, with reserved capacity for transactional. Each provider adapter applies a **token bucket per provider** ([Rate limiting](info:rate-limiting)), retries transient errors with exponential backoff and jitter, and sits behind a circuit breaker ([Reliability patterns](info:reliability-patterns)). Messages that keep failing go to a [dead-letter queue](info:message-queues) with an alert.
3. **Receipts.** Providers report delivery, bounces and invalid tokens asynchronously through **webhooks**. Verify their signatures, expect duplicates and out-of-order callbacks, and update the delivery status idempotently.

**Scheduled sends** live in the `scheduled` table, indexed by `send_at`. Several scheduler instances claim due rows without stepping on each other with `FOR UPDATE SKIP LOCKED`, the same pattern as the [job worker](info:job-worker):

```sql
UPDATE scheduled SET claimed = true
WHERE id IN (
    SELECT id FROM scheduled
    WHERE NOT claimed AND send_at <= now()
    ORDER BY send_at
    LIMIT 100
    FOR UPDATE SKIP LOCKED
)
RETURNING id, user_id;
```

"9 am local time" means computing `send_at` in UTC per user from their time zone. Test it across a daylight-saving change, where 2:30 am may not exist or may happen twice.

## Deep dives

**Campaign fan-out.** A segment of 50 million users is expanded by workers page by page and enqueued in batches. Send in **waves** (1%, then 10%, then the rest) and keep an **abort switch**: a typo in a campaign to 50 million people should be stoppable after the first 500,000.

**Preferences at send time.** Check preferences when the notification is created *and* again when it's sent. A scheduled digest created on Monday must not go out on Friday to someone who unsubscribed on Wednesday.

**Provider failures and fallback.** Providers throttle and go down. When the breaker opens, critical messages can fall back to another channel (push failed, send the login code by SMS) or another vendor. Fallback costs money and can annoy users, so it's a per-template decision.

**Token hygiene.** Providers report invalid device tokens. Delete them promptly: sending to dead tokens wastes your quota and hurts your sender reputation, which slows delivery for everyone.

**The in-app inbox** is a read model per user, a small cousin of [the news feed](info:news-feed), with an unread count maintained as messages arrive and are read. If the user is online, the inbox entry is also pushed over their open connection, like a [chat](info:chat) message.

**Security and privacy.** Push payloads show up on lock screens: no sensitive data in them ("You have a new message", not its contents). Escape template data so a user's name can't inject HTML into an email.

## Failure modes

| Failure | Effect | Mitigation |
|---|---|---|
| Campaign floods the pipeline | Backlog builds | Separate lanes; transactional has reserved workers; promotional waits |
| Provider down | Sends to it fail | Circuit breaker; delay and retry; fallback channel or vendor for critical messages |
| Worker crashes mid-send | Possible duplicate or loss | Idempotency table; provider idempotency keys; retry stuck rows after a timeout |
| Bad template (poison message) | Rendering fails repeatedly | Dead-letter queue and alert; don't block the lane |
| Duplicate upstream events | Same notification requested twice | Idempotency key from the business event |
| Time zone or DST bug | Digest at 3 am | Compute UTC per user; tests around DST changes |

## Trade-offs

- **Duplicates vs. losses:** at-least-once with dedupe accepts a rare duplicate to never lose a message.
- **Real-time vs. batched:** sending immediately vs. batching for provider limits and cost.
- **Fallback channels vs. cost and annoyance:** an SMS when push fails is reliable and expensive.
- **Strict quiet hours vs. urgency:** security alerts may override quiet hours; marketing never does.
- **Central preferences vs. per-channel settings:** one place to honor an unsubscribe vs. flexibility per channel.

## In the interview

**The first five minutes.** Clarify channels, priorities (what must arrive within seconds), campaign sizes and preference rules. Say the numbers: 5,800 per second on average, 83,000 per second during a campaign, provider limits and per-message SMS cost. Say the conclusion: "it's an asynchronous pipeline; the design is about separating urgent from bulk traffic, idempotent sends, and respecting provider limits and user preferences."

**A 45-minute plan.** In minutes: requirements, channels and priorities (0 to 5); the numbers, including the campaign burst and SMS cost (5 to 9); API and data model (9 to 14); the pipeline drawing and the core decision (14 to 22); deep dives on deduplication, provider limits and preferences (22 to 36); failure modes and trade-offs (36 to 42); questions (42 to 45).

**Three deep dives to expect:**

1. How do you avoid sending the same notification twice? (Idempotency key from the event, the claim table, provider keys, the crash window.)
2. A 50-million-user campaign starts: why doesn't a login code get delayed?
3. A provider goes down or starts throttling.

**Trade-offs to name:** duplicates vs. losses, real-time vs. batched, fallback vs. cost.

**Common mistakes:**

- One queue for everything.
- Calling providers synchronously from the request that triggered the notification.
- Claiming "exactly once" without explaining the crash window.
- Forgetting opt-outs, quiet hours and time zones until the end, or entirely.

## Summary

- Accept quickly (`202`) after durable enqueueing, ideally from an outbox; deliver asynchronously through a queue-driven pipeline.
- Separate priority lanes with reserved capacity keep campaigns from delaying urgent messages.
- An idempotency key from the business event, claimed per channel before sending, prevents duplicates; the crash window needs provider keys or accepting rare duplicates.
- Provider adapters need per-provider rate limits, retries with backoff, circuit breakers and fallbacks.
- Check preferences and consent at creation and again at send time, and treat time zones as part of correctness.
