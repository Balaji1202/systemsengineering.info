# A chat and messaging system

A chat app looks simple on screen: a message list, a "sending..." bubble, a double tick for "read". This design is the server side of it, and it pulls almost every earlier topic into one design: long-lived connections, ordering, delivery guarantees, idempotency, presence, fan-out and fast-growing storage.

The interesting parts aren't the features. They're the guarantees: a message is never lost, never shown twice, and always in the same order on every device.

## Requirements

**Functional:**

- One-to-one and group conversations (up to 500 members).
- Send and receive messages in real time; history with scrolling back.
- Delivery and read receipts; presence ("online", "typing").
- Multiple devices per user, all in sync; offline users get a push notification.
- Attachments (as references to uploaded files).

**Non-functional:**

- Delivery in under **200 ms** when both sides are online.
- **No lost messages** once the sender sees "sent".
- **No duplicates** in any client's view, even with retries.
- **The same order** within a conversation on every device.
- Tens of millions of concurrently connected users.

**Out of scope:** end-to-end encryption (mention it: it moves decryption to clients and changes search, backup and multi-device sync) and voice or video.

## Estimates

Assume 50 million daily active users, each sending 40 messages a day:

| Quantity | Estimate |
|---|---|
| Messages | 2 billion/day ≈ **23,000/s** average, **100,000/s** peak |
| Storage | ~500 B per stored message ≈ **1 TB/day**, ~365 TB/year before replication |
| Concurrent connections | 20% of DAU online at peak ≈ **10 million WebSockets** |
| Connection memory | 30 to 60 KB each (kernel buffers plus state; [C10k](info:c10k) measured about 27 KB before any application state) ≈ 300 to 600 GB |
| Gateway servers | at ~50,000 connections each ≈ **200** |

Two numbers drive the design: **10 million open connections**, which need a dedicated tier of stateful servers, and **365 TB a year**, which needs a storage layout built for appends and tiering. 100,000 messages per second is a lot of writes, but they're tiny and spread over millions of conversations.

## API

The client keeps one WebSocket to a **gateway**, authenticated at the upgrade ([WebSockets and backpressure](info:websockets-backpressure)). Messages over it:

```json
{"type": "send",    "conversation_id": 9, "client_msg_id": "5f0c...", "body": "On my way"}
{"type": "ack",     "client_msg_id": "5f0c...", "seq": 1842}
{"type": "message", "conversation_id": 9, "seq": 1842, "sender": 17, "body": "On my way", "ts": "..."}
{"type": "receipt", "conversation_id": 9, "user": 23, "read_up_to": 1842}
```

History is plain HTTP with a cursor:

```text
GET /v1/conversations/9/messages?before=1842&limit=50
```

On reconnect, the client asks for everything after the last `seq` it has per conversation, the pattern from [Resumable streams](info:resumable-streams).

## The core decision: ordering and exactly-once display

Three rules make the guarantees hold.

**1. The server assigns a per-conversation sequence number when it stores the message.** Client timestamps are wrong (phones have bad clocks) and server timestamps from different machines disagree ([Clocks](info:clocks)). The sequence number *is* the order. Every device displays messages sorted by `seq`, so every device shows the same order.

**2. The client generates a message id, and sending is idempotent on it.** A phone on a train sends a message, the connection drops before the `ack` arrives, and the app resends. Without an id, the server stores it twice. With a `client_msg_id`, the retry finds the existing message and returns its original `seq`. This is the [idempotency key](info:reliability-patterns) again.

**3. Delivery is at-least-once, and clients drop duplicates.** The server retries delivery until the device acknowledges; a device that receives a `seq` it already has ignores it. At-least-once plus deduplication is "effectively once", as in [Delivery semantics](info:delivery-semantics).

Here's rules 1 and 2 in Postgres. A row per conversation holds the last sequence number; locking it serializes sends within one conversation, while different conversations proceed in parallel:

```sql
CREATE TABLE conversations (
    id       bigint PRIMARY KEY,
    last_seq bigint NOT NULL DEFAULT 0
);

CREATE TABLE messages (
    conversation_id bigint NOT NULL REFERENCES conversations (id),
    seq             bigint NOT NULL,
    client_msg_id   uuid   NOT NULL,
    sender_id       bigint NOT NULL,
    body            text   NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (conversation_id, seq),
    UNIQUE (conversation_id, client_msg_id)
);
```

```java
// Stores the message once and returns its sequence number.
// A retry with the same clientMsgId returns the original seq.
static long send(Connection db, long conversationId, UUID clientMsgId,
                 long senderId, String body) throws SQLException {
    db.setAutoCommit(false);
    try {
        long lastSeq;
        try (var lock = db.prepareStatement(
                "SELECT last_seq FROM conversations WHERE id = ? FOR UPDATE")) {
            lock.setLong(1, conversationId);
            var rs = lock.executeQuery();
            rs.next();
            lastSeq = rs.getLong(1);
        }
        try (var existing = db.prepareStatement(
                "SELECT seq FROM messages WHERE conversation_id = ? AND client_msg_id = ?")) {
            existing.setLong(1, conversationId);
            existing.setObject(2, clientMsgId);
            var rs = existing.executeQuery();
            if (rs.next()) {                      // a retry: same answer as before
                db.commit();
                return rs.getLong(1);
            }
        }
        long seq = lastSeq + 1;
        try (var insert = db.prepareStatement("""
                INSERT INTO messages (conversation_id, seq, client_msg_id, sender_id, body)
                VALUES (?, ?, ?, ?, ?)""");
             var bump = db.prepareStatement(
                "UPDATE conversations SET last_seq = ? WHERE id = ?")) {
            insert.setLong(1, conversationId);
            insert.setLong(2, seq);
            insert.setObject(3, clientMsgId);
            insert.setLong(4, senderId);
            insert.setString(5, body);
            insert.executeUpdate();
            bump.setLong(1, seq);
            bump.setLong(2, conversationId);
            bump.executeUpdate();
        }
        db.commit();
        return seq;
    } catch (SQLException e) {
        db.rollback();
        throw e;
    }
}
```

We ran it with 8 concurrent senders in one conversation, each sending 100 messages and then **sending every message a second time** with the same `client_msg_id`, as a retrying client would:

```
rows 800, seq 1..800, distinct client ids 800
```

800 messages, numbered 1 to 800 without gaps, no duplicates, and every retry returned the original `seq` (the test asserts it). The row lock is the "single writer per conversation": only one transaction at a time can assign the next number. At 100,000 messages per second spread over millions of conversations, each conversation's lock is rarely contended; a single very busy group chat is the exception, and a reason to cap group size and message rate.

```warn header="Don't order by timestamp"
Sorting by `created_at` looks fine in testing and breaks in production: two messages in the same millisecond, two servers with clocks 30 ms apart, or a client clock set to last year. Order by a sequence number assigned by one writer.
```

## Data model

```text
messages        (conversation_id, seq) PK, client_msg_id UNIQUE per conversation, sender, body, created_at
conversations   (id, last_seq, type, created_at)
members         (conversation_id, user_id, role, read_up_to_seq)
user_inbox      (user_id, conversation_id, last_seq)        -- for "my conversations" sorted by activity
```

Messages are an **append-only log per conversation**: writes append at the end, reads take the most recent range. Partition by `conversation_id` so a conversation lives in one partition and reads never fan out. That pattern suits log-structured stores (Cassandra, ScyllaDB, DynamoDB) as well as partitioned Postgres ([Partitioning](info:partitioning)).

Read receipts are a **per-member cursor**, `read_up_to_seq`, not a flag per message: "I've read everything up to 1842" is one update, however many messages it covers.

At 365 TB a year, plan **tiering**: recent months on fast storage, older history compressed in object storage, fetched on demand when someone scrolls back that far.

## Architecture

![Chat architecture](chat-architecture.svg)

**Gateways** are the only stateful tier: each holds tens of thousands of open sockets and nothing else. They authenticate, forward sends to the **chat service**, and push messages down to the devices they hold.

The **chat service** is stateless. It checks that the sender is a member of the conversation, appends the message (assigning `seq`), acks the sender, and publishes a "message stored" event. The [outbox](info:outbox) keeps the stored message and the event consistent; partitioning the event stream by `conversation_id` keeps each conversation's events in order ([Partitions and keys](info:partitions-keys)).

**Delivery workers** take each event, look up the conversation's members, and find each member's devices in the **session registry**, a Redis map of `user -> gateway` with a short TTL refreshed by heartbeats. The worker sends the message to those gateways (over a pub/sub channel per gateway), which push it down the right sockets. Members with no live connection get a **push notification** instead; their messages are already stored, so they sync on reconnect.

## Deep dives

**Reconnect storms and deploys.** Redeploying a gateway drops 50,000 connections at once. If they all reconnect immediately, the next gateway falls over. Drain gateways one at a time, and have clients reconnect with exponential backoff and jitter. Since every client resumes from its last `seq`, a reconnect loses nothing.

**Slow consumers.** A phone on a bad network reads slower than messages arrive. An unbounded per-connection queue grows until the gateway runs out of memory. Bound the queue; when it overflows, close the connection and let the client resume from its `seq` ([WebSockets and backpressure](info:websockets-backpressure)).

**Group fan-out.** A message to a 500-member group is stored once and delivered 500 times. For much larger groups (channels with 100,000 members), use the [news feed](info:news-feed) insight: don't push the message to everyone; push a lightweight "conversation 9 has new messages" hint and let clients fetch.

**Presence.** "Online" is a key with a TTL, refreshed by heartbeats. "Typing" events are ephemeral: never stored, dropped under load. Presence fan-out is surprisingly expensive (every change goes to every contact who's online), so throttle and coalesce it.

**Multiple devices.** Each device has its own cursor per conversation and syncs from the log. The sender's other devices receive the sent message like any recipient.

**Media.** Upload to object storage with a pre-signed URL; the message carries only a reference. Thumbnails are generated asynchronously.

**Security.** Authorize **membership on every operation**, not only at connect: a user removed from a group must stop receiving its messages immediately ([Authentication and authorization](info:authn-authz)). Rate limit senders.

## Failure modes

| Failure | Effect | Mitigation |
|---|---|---|
| Gateway crash | Its clients disconnect | Clients reconnect elsewhere with jitter and resume from their `seq`; registry entries expire by TTL |
| Message store partition down | Sends to those conversations fail | Clients keep unsent messages in a local outbox and retry with the same `client_msg_id`; nothing is silently lost |
| Delivery backlog | Messages arrive late | Alert on consumer lag; messages are stored, so nothing is lost |
| Duplicate delivery | Same message pushed twice | Clients drop messages whose `seq` they already have |
| Two writers assign `seq` | Conflicting order | One writer per conversation (the row lock, or a partition leader with fencing, see [Process pauses and fencing](info:process-pauses-fencing)) |

## Trade-offs

- **Per-conversation order vs. global order:** per-conversation is cheap and enough; nobody needs a global order of all chats.
- **At-least-once plus dedupe vs. "exactly once":** the former is achievable; claims of the latter usually hide the former.
- **Push to every member vs. notify-and-fetch:** low latency for small groups vs. bounded work for huge ones.
- **Retention vs. cost:** keeping all history forever is 365 TB a year and growing.
- **End-to-end encryption vs. server features:** privacy vs. server-side search, moderation and easy multi-device sync.

## In the interview

**The first five minutes.** Clarify one-to-one vs. groups and the maximum group size, multi-device, history retention, and receipts. Say the numbers: 23,000 messages per second on average, 10 million open connections, 1 TB a day. Say the conclusion: "the guarantees drive this design: per-conversation sequence numbers for order, client message ids for idempotency, and at-least-once delivery with client-side dedupe; the connection tier and storage growth drive the infrastructure."

**A 45-minute plan.** In minutes: requirements and the connection and storage numbers (0 to 6); the protocol and API (6 to 12); ordering and delivery guarantees, the core decision (12 to 20); data model and the architecture with one message traced end to end (20 to 27); deep dives on retries, reconnects and group fan-out (27 to 38); failure modes and trade-offs (38 to 43); questions (43 to 45).

**Three deep dives to expect:**

1. How do you order messages, and why not timestamps?
2. The phone retries a send after a timeout: why doesn't the message appear twice?
3. A gateway crashes, or you deploy all gateways: what do clients do?

**Trade-offs to name:** at-least-once with dedupe vs. exactly-once, push vs. notify-and-fetch for big groups, retention cost.

**Common mistakes:**

- Ordering by client or server timestamps.
- No client-generated id, so retries duplicate messages.
- Treating the WebSocket as reliable: no resume from a cursor after reconnect.
- Ignoring the cost of 10 million connections, or of presence fan-out.

## Summary

- Order within a conversation comes from a sequence number assigned by a single writer when the message is stored, never from timestamps.
- A client-generated message id makes sends idempotent; at-least-once delivery plus client-side dedupe by `seq` gives exactly-once display.
- Messages are an append-only log partitioned by conversation; receipts are per-member cursors.
- Gateways hold connections and nothing else; a session registry routes messages to them; offline users sync from their cursor and get push notifications.
- Plan for reconnect storms, slow consumers, and storage tiering from the start.
