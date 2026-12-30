# Webhooks

Connecting to a customer's tool ([the previous article](info:saas-oauth-tokens)) lets you call *it*. Often you also need it to call *you*: a deal moved to "won" in the CRM, a message was posted in Slack, a payment succeeded. Polling every tenant's account every minute for changes would burn your [rate limits](info:external-rate-limits) and still be late. Instead, the provider sends an HTTP request to a URL you registered: a **webhook**.

A webhook is a callback across the internet: "when this happens, call me here". It comes with everything that makes the internet hard: the caller is a stranger, the network drops requests, and the provider retries, so the same event arrives twice, late, or out of order. This article covers both directions: receiving webhooks from the tools your customers use, and sending webhooks to your customers' systems.

## Receiving: the rules

A webhook endpoint is a public URL that changes your data. Anyone on the internet can send it a request. So the receiver has four jobs, in this order:

![Verify, deduplicate, enqueue, acknowledge; a worker does the rest](webhooks-receive-path.svg)

1. **Check the timestamp**, to reject old requests replayed by someone who captured them.
2. **Verify the signature** over the raw body, to prove the request came from the provider and wasn't modified.
3. **Deduplicate** by the event id, because providers deliver *at least once*.
4. **Enqueue and acknowledge fast**, and do the real work in a worker.

### Signatures with HMAC

When you register a webhook, the provider gives you a **signing secret**, a random key only the two of you know. For each delivery it computes an **HMAC** (a hash keyed by the secret, here HMAC-SHA256) over the request's content and sends it in a header. You compute the same HMAC with your copy of the secret. If they match, the sender knew the secret, and the content wasn't changed in transit.

Every provider has its own header names and its own recipe for what exactly is signed, so read their docs. A common shape, used by the Standard Webhooks specification and close to what many providers do, is three headers:

```text
webhook-id: evt_1
webhook-timestamp: 1767052800
webhook-signature: v1,K5oZfzN95Z9UVu1EsfQmfVNQhnkZ2pj9o9NDN/H/pI4=
```

The signature covers `id.timestamp.body`. Signing the id and the timestamp along with the body means an attacker can't take a captured request and change its timestamp to make it look fresh, or change its id to get past deduplication.

### Replay protection

A valid signed request stays valid forever, unless the timestamp is checked. An attacker who captures one request (from a log, a proxy, a misconfigured debugging tool) could otherwise send it again next week. So reject requests whose timestamp is more than a few minutes from your clock; five minutes is a common tolerance. Within that window, deduplication by event id catches replays.

### Idempotency by event id

Providers retry when they don't get a 2xx in time, and sometimes when they did. So the same event arrives more than once, and your handler must be **idempotent**: processing an event twice has the same effect as processing it once ([delivery semantics](info:delivery-semantics) explains why exactly-once delivery isn't on offer, and [reliability patterns](info:reliability-patterns) covers deduplication in general).

The simplest way is an inbox table with the event id as its key:

```sql
CREATE TABLE webhook_inbox (
    provider    text        NOT NULL,
    event_id    text        NOT NULL,
    tenant_id   uuid        NOT NULL,
    body        jsonb       NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    processed_at timestamptz,
    PRIMARY KEY (provider, event_id)
);

INSERT INTO webhook_inbox (provider, event_id, tenant_id, body)
VALUES ($1, $2, $3, $4)
ON CONFLICT DO NOTHING;            -- 0 rows inserted: a duplicate, acknowledge and stop
```

The insert records the id and stores the event for processing in one step. If the receiver instead recorded the id in one place and put the event on a queue in another, a crash between the two would lose the event or process it twice. The inbox *is* the queue here, and a [job worker](info:job-worker) claims unprocessed rows from it.

The `tenant_id` comes from the payload's external account id (the Slack workspace, the CRM org), looked up in your connections table. An event for an account you don't know, or a connection that's been revoked, is acknowledged and dropped.

### Acknowledge fast

Providers wait only a few seconds for your response (each sets its own timeout), and they treat a slow response as a failure and retry. If your handler calls three APIs and writes a report before replying, a slow moment turns into retries, the retries add load, and you have a retry storm. So the receiver only verifies, stores and replies. The worker does the slow part, with its own retries and [backoff](info:reliability-patterns), and in the right tenant's context.

## A receiver in Java

Here is the whole receive path with the JDK's `HttpServer` and `javax.crypto`. An in-memory set and queue stand in for the inbox table, and the program plays the sender too, so you can see each check fire:

```java
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;

public class WebhookReceiver {
    static final long TOLERANCE_SECONDS = 300;

    record Event(String id, String body) {}

    static final BlockingQueue<Event> queue = new LinkedBlockingQueue<>();
    static final Set<String> seen = ConcurrentHashMap.newKeySet();    // a table in production

    static String sign(byte[] secret, String id, long timestamp, byte[] body) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(secret, "HmacSHA256"));
        mac.update((id + "." + timestamp + ".").getBytes(StandardCharsets.UTF_8));
        return "v1," + Base64.getEncoder().encodeToString(mac.doFinal(body));
    }

    static void handle(HttpExchange ex, byte[] secret) throws Exception {
        byte[] body = ex.getRequestBody().readAllBytes();             // raw bytes, before any parsing
        String id = ex.getRequestHeaders().getFirst("webhook-id");
        String ts = ex.getRequestHeaders().getFirst("webhook-timestamp");
        String sig = ex.getRequestHeaders().getFirst("webhook-signature");
        if (id == null || ts == null || sig == null) { reply(ex, 400, "missing headers"); return; }

        long timestamp = Long.parseLong(ts);
        if (Math.abs(Instant.now().getEpochSecond() - timestamp) > TOLERANCE_SECONDS) {
            reply(ex, 401, "stale timestamp"); return;
        }
        byte[] expected = sign(secret, id, timestamp, body).getBytes(StandardCharsets.UTF_8);
        if (!MessageDigest.isEqual(expected, sig.getBytes(StandardCharsets.UTF_8))) {
            reply(ex, 401, "bad signature"); return;
        }
        if (!seen.add(id)) { reply(ex, 200, "duplicate, ignored"); return; }

        queue.put(new Event(id, new String(body, StandardCharsets.UTF_8)));
        reply(ex, 202, "queued");
    }

    static void reply(HttpExchange ex, int status, String text) throws Exception {
        byte[] out = text.getBytes(StandardCharsets.UTF_8);
        ex.sendResponseHeaders(status, out.length);
        ex.getResponseBody().write(out);
        ex.close();
    }

    public static void main(String[] args) throws Exception {
        byte[] secret = Base64.getDecoder().decode(System.getenv("WEBHOOK_SECRET"));

        HttpServer server = HttpServer.create(new InetSocketAddress("localhost", 0), 0);
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
        server.createContext("/webhooks/crm", ex -> {
            try { handle(ex, secret); } catch (Exception e) { ex.sendResponseHeaders(500, -1); ex.close(); }
        });
        server.start();

        Thread.ofVirtual().start(() -> {                              // the worker
            while (true) {
                try {
                    Event e = queue.take();
                    Thread.sleep(500);                                // slow work: API calls, DB writes
                    System.out.println("  worker processed " + e.id());
                } catch (InterruptedException ie) { return; }
            }
        });

        // Play the sender.
        var client = HttpClient.newHttpClient();
        URI uri = URI.create("http://localhost:" + server.getAddress().getPort() + "/webhooks/crm");
        byte[] body = "{\"type\":\"deal.updated\",\"deal\":\"D-1001\",\"stage\":\"won\"}"
                .getBytes(StandardCharsets.UTF_8);
        long now = Instant.now().getEpochSecond();
        String goodSig = sign(secret, "evt_1", now, body);

        send(client, uri, "valid", "evt_1", now, goodSig, body);
        send(client, uri, "redelivered", "evt_1", now, goodSig, body);
        send(client, uri, "tampered body", "evt_1", now, goodSig,
                "{\"type\":\"deal.updated\",\"deal\":\"D-1001\",\"stage\":\"lost\"}".getBytes());
        send(client, uri, "replayed later", "evt_2", now - 600, sign(secret, "evt_2", now - 600, body), body);
        send(client, uri, "wrong secret", "evt_3", now, sign("other".getBytes(), "evt_3", now, body), body);

        Thread.sleep(800);
        server.stop(0);
    }

    static void send(HttpClient client, URI uri, String label, String id, long ts, String sig, byte[] body)
            throws Exception {
        var req = HttpRequest.newBuilder(uri)
                .header("webhook-id", id)
                .header("webhook-timestamp", Long.toString(ts))
                .header("webhook-signature", sig)
                .POST(HttpRequest.BodyPublishers.ofByteArray(body))
                .build();
        long start = System.nanoTime();
        var resp = client.send(req, HttpResponse.BodyHandlers.ofString());
        long ms = (System.nanoTime() - start) / 1_000_000;
        System.out.printf("%-15s -> %d %s (%d ms)%n", label, resp.statusCode(), resp.body(), ms);
    }
}
```

Run it with `WEBHOOK_SECRET=$(openssl rand -base64 32) java WebhookReceiver.java`. A typical run:

```
valid           -> 202 queued (72 ms)
redelivered     -> 200 duplicate, ignored (13 ms)
tampered body   -> 401 bad signature (2 ms)
replayed later  -> 401 stale timestamp (1 ms)
wrong secret    -> 401 bad signature (2 ms)
  worker processed evt_1
```

The valid event was acknowledged long before the worker finished its half-second of work (most of the 72 ms is the first connection and JVM warm-up). The redelivery got a 2xx, not an error: from the provider's point of view, the event was delivered, and an error would only cause more retries. Changing `won` to `lost` in the body broke the signature. The ten-minute-old request was rejected even though its signature was valid.

```warn header="Verify the raw bytes"
Compute the HMAC over the exact bytes you received, before any parsing. If a framework parses the JSON and you re-serialize it to verify, whitespace and key order can change, and valid signatures fail. In Spring, take the body as `byte[]` or `String` for webhook endpoints, not as a mapped object.
```

```warn header="Compare in constant time"
`MessageDigest.isEqual` takes the same time whether the first byte or the last one differs. `String.equals` returns at the first difference, and that timing difference can, in principle, help an attacker guess a valid signature byte by byte.
```

## Ordering and thin events

Webhooks arrive out of order. A retry of an older event can land after a newer one, and "deal updated: stage negotiation" may arrive after "deal updated: stage won". Two defenses:

- Compare a version or `updated_at` from the payload with what you stored, and ignore older ones.
- Treat the webhook as a **notification**, not the data: "deal D-1001 changed". The worker then fetches the current state from the provider's API with the tenant's token. Out-of-order and duplicate events then do no harm: each one leads to reading the latest state. Some providers send these **thin events** on purpose. The cost is an API call per event, which counts against the [provider's rate limits](info:external-rate-limits).

## Sending webhooks to your customers

Your own product probably sends webhooks too: "ticket created", "AI summary ready". Now you're the provider, and the rules flip: you sign, you retry, and you must not let one customer's broken endpoint hurt anyone else.

**Sign every delivery** with a per-endpoint secret, using the scheme above, and document it with verification code examples. Support rotating the secret without downtime; the first task below builds that.

**Deliver from a queue, never inline.** When a ticket is created, write a delivery row in the same transaction ([the outbox pattern](info:outbox)), and let delivery workers send it:

```sql
CREATE TABLE webhook_deliveries (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tenant_id       uuid        NOT NULL,
    endpoint_id     bigint      NOT NULL,
    event_id        text        NOT NULL,           -- same id on every attempt
    payload         jsonb       NOT NULL,
    attempt         int         NOT NULL DEFAULT 0,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    status          text        NOT NULL DEFAULT 'pending',  -- pending, delivered, failed
    last_status_code int,
    last_error      text,
    last_latency_ms int
);
```

**Retry with backoff and jitter.** Endpoints go down for deploys, and customers fix bugs. Retry for a day or more, with exponential backoff, a cap, and jitter, as in [reliability patterns](info:reliability-patterns), so that a thousand deliveries that failed together don't all retry in the same second. Decide from the response what to do next:

```java
static Duration backoff(int attempt) {
    long ceiling = Math.min(CAP.toMillis(), BASE.toMillis() << Math.min(attempt, 20));
    return Duration.ofMillis(ThreadLocalRandom.current().nextLong(ceiling + 1));
}

static Outcome classify(int status) {     // 0 = no response (timeout, connection refused)
    if (status >= 200 && status < 300) return Outcome.DELIVERED;
    if (status == 0 || status == 408 || status == 429 || status >= 500) return Outcome.RETRY;
    return Outcome.GIVE_UP;   // other 4xx: their endpoint rejects this event; retrying won't help
}
```

With a 30-second base and a 6-hour cap, a typical run printed waits of 9 s, 14 s, 1 min 51 s, 1 min 34 s, 3 min 23 s and 9 min 33 s for the first six attempts: random, but within a doubling ceiling. Use short timeouts on each attempt (a few seconds), because a slow endpoint holds a worker.

**Break the circuit per endpoint.** One customer's endpoint that times out on every request would otherwise eat your delivery workers' time and delay every other tenant's webhooks. Track failures per endpoint; after several consecutive failures, pause deliveries to it for a while and then probe with one request ([reliability patterns](info:reliability-patterns) introduced the circuit breaker). After days of failure, disable the endpoint and email the customer. Pending deliveries wait; they aren't dropped. Give each endpoint its own concurrency limit too, so a slow endpoint can't hold all the workers at once. The second task builds the breaker.

**Show the delivery log.** Customers debugging their integration need to see what you sent: each attempt's time, status code, latency and the first part of the response body, plus a "resend" button. It turns support tickets ("your webhooks don't work") into self-service ("our endpoint returned 500 at 14:02, we see it"). It's also why the table keeps `last_status_code` and `last_error`; a separate attempts table keeps the full history.

```warn header="Customer URLs are untrusted"
A webhook URL is a URL a customer typed in, and your servers will request it. Without care, a customer registers `http://169.254.169.254/...` or `http://localhost:8080/admin` and uses your delivery workers to reach your internal network. That's server-side request forgery: validate URLs, resolve and check the address at send time, and send from an egress path that can't reach internal addresses ([injection and SSRF](info:injection-ssrf), [egress control](info:egress-control)).
```

## Summary

- A webhook receiver is a public endpoint: check the timestamp, verify an HMAC over the raw body with a constant-time comparison, deduplicate by event id, then enqueue and reply 2xx fast.
- An inbox table with the event id as primary key both deduplicates and queues, in one atomic insert. Find the tenant from the payload's external account id.
- Duplicates get a 2xx, not an error. Out-of-order events are handled with versions, or by treating the webhook as a notification and fetching current state.
- When sending, sign every delivery, deliver from a queue written in the same transaction as the change, retry with capped exponential backoff and jitter, and classify responses into delivered, retry and give up.
- Isolate customers' endpoints from each other with per-endpoint circuit breakers and concurrency limits, show customers a delivery log, and treat their URLs as SSRF risks.
