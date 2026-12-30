# Message queues

One idea runs through this whole article: **put work in a queue so the caller doesn't wait for it.**

When a user clicks "Place order", the backend shouldn't make them wait while it sends a confirmation email, renders a PDF invoice and updates analytics. It does the essential part, saving the order, puts the rest on a **message queue**, and replies. Other programs, **workers** (or consumers), pick the work up in the background.

Queues give you three things:

- They **absorb spikes**: a burst of requests becomes a backlog that workers drain at their own pace.
- They **decouple** services: the sender doesn't need the receiver to be running right now.
- They let you **retry** work that failed, without the user waiting.

## The vocabulary

- **Producer**: the code that publishes a message.
- **Broker**: the server that stores messages until they're processed. RabbitMQ, Amazon SQS, Kafka and Redis Streams are brokers.
- **Queue** or **topic**: a named place where messages wait.
- **Consumer** or **worker**: the code that processes messages.
- **Acknowledgment** (ack): the consumer telling the broker "I've finished this one".

## Two families: queues and logs

**A queue** (RabbitMQ, SQS) is a to-do list. The broker hands each message to one consumer and deletes it once acknowledged. You think in jobs: "send this email", "resize this image".

**A log** (Kafka, Redis Streams) is an append-only history. Messages aren't deleted when they're read; each consumer group remembers its own position in the log and can re-read old messages. Several groups can each read every message: the email service and the analytics service both see every "order placed" event. Kafka splits a topic into partitions to scale, and keeps order only within a partition. The [events and streaming](info:log-abstraction) chapter goes deep on logs.

Rule of thumb: use a queue for "do this task once"; use a log when several systems need the same events, when you need to replay history, or for very high throughput. If you're using Spring, [Messaging with Kafka](https://balaji1202.github.io/java.info/messaging.html) shows the framework side.

For the examples we'll use **Redis Streams**, because Redis is already running and a stream with a consumer group behaves like a queue with acknowledgments. The ideas carry over to every broker; only the command names differ.

## Publishing and consuming with Redis Streams

The commands you need:

- `XADD jobs * job email-0` appends a message to the stream `jobs`. The `*` asks Redis to generate an id such as `1767052800000-0` (a timestamp and a sequence number).
- `XGROUP CREATE jobs mailers 0 MKSTREAM` creates a **consumer group** named `mailers`. Each message goes to one consumer in the group.
- `XREADGROUP GROUP mailers worker-a COUNT 3 STREAMS jobs >` asks for up to 3 messages that nobody in the group has received yet (that's what `>` means).
- `XACK jobs mailers <id>` acknowledges a message.

Between delivery and ack, a message sits in the group's **pending entries list**. That list is what makes the next section work.

## How acknowledgment protects you

The most important behavior of any queue is what happens when a worker dies in the middle of its work.

![A broker with delivered and unacknowledged messages](message-queue-ack.svg)

This program publishes 10 jobs. `worker-a` takes 3 and "crashes": it never acknowledges them. Then `worker-b` comes along:

```java
import redis.clients.jedis.Jedis;
import redis.clients.jedis.StreamEntryID;
import redis.clients.jedis.params.XAutoClaimParams;
import redis.clients.jedis.params.XReadGroupParams;
import redis.clients.jedis.resps.StreamEntry;
import java.util.List;
import java.util.Map;

public class AckDemo {
    public static void main(String[] args) throws Exception {
        try (var redis = new Jedis("localhost", 6379)) {
            redis.del("jobs");
            redis.xgroupCreate("jobs", "mailers", new StreamEntryID(), true);   // group starts at the beginning; create the stream

            // Producer: publish 10 jobs
            for (int i = 0; i < 10; i++) {
                redis.xadd("jobs", StreamEntryID.NEW_ENTRY, Map.of("job", "email-" + i));
            }
            System.out.println("published: " + redis.xlen("jobs"));

            // worker-a takes 3 jobs and "crashes" before acknowledging any of them
            var taken = read(redis, "worker-a", 3);
            System.out.println("worker-a took: " + jobs(taken));
            var pending = redis.xpending("jobs", "mailers");
            System.out.println("pending: " + pending.getTotal() + " " + pending.getConsumerMessageCount());

            // worker-b claims anything idle for at least 1 second, then reads new jobs
            Thread.sleep(1000);
            var claimed = redis.xautoclaim("jobs", "mailers", "worker-b", 1000,
                    new StreamEntryID(), new XAutoClaimParams().count(10)).getValue();
            System.out.println("worker-b reclaimed: " + jobs(claimed));
            var fresh = read(redis, "worker-b", 10);
            System.out.println("worker-b read new: " + jobs(fresh));
            for (var e : claimed) redis.xack("jobs", "mailers", e.getID());   // ack after the work is done
            for (var e : fresh) redis.xack("jobs", "mailers", e.getID());
            System.out.println("pending: " + redis.xpending("jobs", "mailers").getTotal());
        }
    }

    // XREADGROUP ... STREAMS jobs >   (">" means: messages never delivered to anyone in this group)
    static List<StreamEntry> read(Jedis redis, String consumer, int count) {
        var result = redis.xreadGroup("mailers", consumer, new XReadGroupParams().count(count),
                Map.of("jobs", StreamEntryID.XREADGROUP_UNDELIVERED_ENTRY));
        return result == null ? List.of() : result.getFirst().getValue();
    }

    static List<String> jobs(List<StreamEntry> entries) {
        return entries.stream().map(e -> e.getFields().get("job")).toList();
    }
}
```

```
published: 10
worker-a took: [email-0, email-1, email-2]
pending: 3 {worker-a=3}
worker-b reclaimed: [email-0, email-1, email-2]
worker-b read new: [email-3, email-4, email-5, email-6, email-7, email-8, email-9]
pending: 0
```

Nothing was lost. Because `worker-a` never said "done", its three jobs stayed pending, and `XAUTOCLAIM` let `worker-b` take over every message that had been idle for at least a second. Brokers differ in mechanics (RabbitMQ requeues a dead consumer's messages when its connection drops; SQS makes a message visible again after a *visibility timeout*), but the contract is the same: **no ack, no delete**.

That contract gives you **at-least-once delivery**: every message is delivered one or more times. The price is in "or more". If a worker sends the email and then dies before its ack, the message is delivered again and the customer gets two emails. So the rule that follows is: **consumers must be idempotent**, meaning that processing a message twice has the same effect as processing it once. [Reliability patterns](info:reliability-patterns) turns that into code.

```warn header="Ack after the work, never before"
Acknowledging a message as soon as you receive it, before doing the work, turns a crash into silent data loss: the broker deleted the message, and the work never happened. That's at-most-once delivery. Ack only after the work's effects are safely stored.
```

## Prefetch is backpressure

`COUNT 3` in `XREADGROUP` limits how many messages a worker takes at once. Other brokers call this the **prefetch** limit (RabbitMQ) or the batch size. It matters for two reasons. A worker that grabs 1,000 messages and then dies holds them all hostage until they time out. And messages a worker hasn't started yet are better off in the broker, where they're visible, where you can count them, and where another worker can take them.

Keeping work in the broker until someone is ready for it is a form of **backpressure**: a slow consumer pushes back on the system instead of buckling. Watch two numbers:

- **Queue depth**: how many messages are waiting.
- **Lag**: how far behind the newest message the consumers are, in messages or in seconds.

If either grows steadily, the consumers can't keep up. Add workers, make the work faster, or shed load. A queue that only ever grows will eventually run its broker out of memory or disk.

## Poison messages and dead letters

Some messages can never succeed: a malformed payload, an email address that fails validation, a bug triggered by one specific input. Retried forever, such a **poison message** wastes capacity, and on brokers that keep order, it can block every message behind it.

The remedy is a **dead-letter queue** (DLQ): after a message has failed a set number of times, move it to a separate queue, with the reason, where a person or a tool can look at it. RabbitMQ and SQS have this built in. With Redis Streams, you build it from the delivery counter that the pending entries list keeps for each message:

```java
import redis.clients.jedis.Jedis;
import redis.clients.jedis.StreamEntryID;
import redis.clients.jedis.params.XAutoClaimParams;
import redis.clients.jedis.params.XPendingParams;
import redis.clients.jedis.params.XReadGroupParams;
import redis.clients.jedis.resps.StreamEntry;
import java.util.*;

public class DeadLetters {
    static final int MAX_DELIVERIES = 3;
    static final long RETRY_AFTER_MS = 200;                   // a message idle this long is taken over

    public static void main(String[] args) throws Exception {
        try (var redis = new Jedis("localhost", 6379)) {
            redis.del("jobs", "jobs:dead");
            redis.xgroupCreate("jobs", "mailers", new StreamEntryID(), true);
            for (int i = 0; i < 10; i++) {
                redis.xadd("jobs", StreamEntryID.NEW_ENTRY, Map.of("job", String.valueOf(i)));
            }

            var processed = new ArrayList<String>();
            long quietSince = System.currentTimeMillis();
            while (System.currentTimeMillis() - quietSince < 1000) {     // stop after 1 s with nothing to do
                List<StreamEntry> batch = redis.xautoclaim("jobs", "mailers", "worker", RETRY_AFTER_MS,
                        new StreamEntryID(), new XAutoClaimParams().count(3)).getValue();   // stuck messages first
                if (batch.isEmpty()) {
                    var fresh = redis.xreadGroup("mailers", "worker", new XReadGroupParams().count(3).block(100),
                            Map.of("jobs", StreamEntryID.XREADGROUP_UNDELIVERED_ENTRY));
                    batch = fresh == null ? List.of() : fresh.getFirst().getValue();
                }
                if (!batch.isEmpty()) quietSince = System.currentTimeMillis();

                for (StreamEntry e : batch) {
                    String job = e.getFields().get("job");
                    if (deliveries(redis, e.getID()) > MAX_DELIVERIES) {      // tried enough: dead-letter it
                        redis.xadd("jobs:dead", StreamEntryID.NEW_ENTRY,
                                Map.of("job", job, "reason", "failed " + MAX_DELIVERIES + " times"));
                        redis.xack("jobs", "mailers", e.getID());
                        continue;
                    }
                    try {
                        send(job);
                        redis.xack("jobs", "mailers", e.getID());              // ack only after the work succeeded
                        processed.add(job);
                    } catch (RuntimeException ex) {
                        // no ack: the message stays pending and is reclaimed after RETRY_AFTER_MS
                    }
                }
            }
            System.out.println("processed:     " + processed);
            System.out.println("dead-lettered: " + redis.xrange("jobs:dead", "-", "+").stream()
                    .map(e -> e.getFields().get("job") + " (" + e.getFields().get("reason") + ")").toList());
            System.out.println("pending:       " + redis.xpending("jobs", "mailers").getTotal());
        }
    }

    // How many times this message has been handed to a consumer
    static long deliveries(Jedis redis, StreamEntryID id) {
        return redis.xpending("jobs", "mailers", new XPendingParams(id, id, 1))
                .getFirst().getDeliveredTimes();
    }

    static void send(String job) {
        if (job.equals("7")) throw new IllegalArgumentException("malformed address");   // the poison message
    }
}
```

```
processed:     [0, 1, 2, 3, 4, 5, 6, 8, 9]
dead-lettered: [7 (failed 3 times)]
pending:       0
```

The nine good jobs went through. Job 7 failed, was redelivered after 200 ms, failed again, and on its fourth delivery was moved to `jobs:dead` with its reason instead of looping forever. Every message ended up either acknowledged or dead-lettered.

A dead-letter queue is only useful if someone looks at it. Alert on its depth: anything in it means a bug or bad data, and the people who can fix it need to know.

## Ordering and "exactly once"

**Ordering** is guaranteed only within one queue or partition, and only if one consumer processes it in sequence. With several workers, messages finish in whatever order the workers happen to finish them: the first task shows it. If order matters per entity, say all the events of one order, route every message for that entity to the same partition or queue, and process it sequentially. [Partitions and keys](info:partitions-keys) does that with Kafka.

**Exactly-once delivery** between independent systems isn't something a broker can promise on its own. A worker can always crash after the effect and before the ack. What systems actually achieve is **at-least-once delivery plus idempotent processing**, which has the same visible result. Be suspicious of any "exactly once" claim that doesn't say how duplicates are handled. [Delivery semantics](info:delivery-semantics) looks at the guarantees Kafka does offer.

## Where messages come from: the dual-write trap

A common bug: the service saves the order in PostgreSQL, then publishes "order placed" to the broker. If the process crashes between those two steps, the order exists and no message was ever sent: no email, no invoice. Publish first and save second, and a crash leaves a message about an order that doesn't exist, which is worse.

Two systems can't be updated atomically. The **outbox pattern** avoids the problem: write the message into an `outbox` table **in the same database transaction** as the order, and let a separate relay publish outbox rows to the broker, retrying until it succeeds. The relay can publish a row twice, which idempotent consumers absorb. [The outbox pattern](info:outbox) builds one. A simpler variant, where the table *is* the queue, is [the job worker](info:job-worker) at the end of this chapter.

## What goes wrong in real systems

- **Acking before processing**, so a crash silently loses work.
- **Non-idempotent consumers** that charge twice or email twice on redelivery.
- **No dead-letter queue**, so one poison message loops forever.
- **Unbounded queues.** A producer faster than its consumers grows the backlog until the broker runs out of memory or disk.
- **Huge messages.** Put large payloads in object storage and send a reference.
- **Assuming order** with several consumers.

## Summary

- A message queue lets the caller hand off slow work and reply at once. Workers process it in the background, absorbing spikes and retrying failures.
- Queues (RabbitMQ, SQS) hand each message to one consumer and delete it on ack. Logs (Kafka, Redis Streams) keep history, which several consumer groups can read independently.
- A message is removed only after an ack. A worker that dies leaves its messages pending, and another worker takes them over. That's at-least-once delivery, so consumers must be idempotent.
- Ack after the work, never before. Limit how many messages a worker takes at once, and watch queue depth and lag.
- After a few failed deliveries, move a message to a dead-letter queue with its reason, and alert on that queue.
- Order holds only within one partition processed sequentially. "Exactly once" in practice means at-least-once plus idempotence.
- Saving to the database and then publishing can lose messages; write them to an outbox table in the same transaction.
