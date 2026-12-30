# Calling third-party APIs for many tenants

Once customers [connect their tools](info:saas-oauth-tokens), your product calls those tools' APIs all day: syncing CRM deals, fetching a Slack thread to summarize, reading a Drive folder to index for search, running the tool calls of an AI agent. Every one of those APIs has rate limits, and you are calling it on behalf of hundreds or thousands of tenants at once.

With one user and one limit, staying under a rate limit is easy: wait between requests. Here the problem has more dimensions: some limits are per customer account, some are per your whole app across all customers, some are per second and some per day, and you discover some of them only when the provider answers `429 Too Many Requests`. And there's a fairness problem a single user never has: one tenant's two-year history import must not stop another tenant's assistant from answering a question.

[Rate limiting](info:rate-limiting) covered the other side: protecting *your* API with token buckets. This article is about being a good client of *someone else's* API, with many tenants sharing your budget.

## Every limit has a key

Read a provider's rate-limit docs and ask of each limit: **what is it counted per?** That's its key, and it decides who shares it.

- **Per customer account.** Counted per workspace, org or user of the provider. Slack's Web API, for example, documents rate-limit tiers per method, counted per workspace for your app. Each tenant has its own budget; one tenant hitting it doesn't affect others.
- **Per your app.** Counted per OAuth client or API project, across every customer. Google APIs, for example, have quotas per project as well as per user. Every tenant shares this one; a single tenant's burst can exhaust it for everyone.
- **Per time window.** Per second or minute (a rate), per day (a quota; Salesforce, for example, limits API requests per org over a rolling 24 hours), or concurrent requests in flight.
- **Per method.** Search and bulk endpoints are often limited more strictly than simple reads.

So a single API call may have to fit inside several budgets at once: the tenant's account for this method, and your app's global quota. Model each budget as a [token bucket](info:rate-limiting) with its own key, such as `crm:org:00D5e000001` or `crm:app`, and let a call go out only when every bucket that applies has a token. With several workers on several machines, the buckets live in Redis, as in the rate-limiting article, so that all workers draw from the same budget.

Set your buckets a little *under* the documented limits. Providers count with their own clocks and windows, your workers' clocks differ, and a bucket that allows a burst of 3 followed by a steady 3 per second can exceed a "3 per rolling second" window. The demo below hit exactly that until its per-tenant bucket stopped allowing bursts.

## Honoring 429 and Retry-After

However careful your buckets, you'll get `429 Too Many Requests` (some providers use 503, or a 200 with an error body; read the docs). The response often carries a `Retry-After` header: either a number of seconds or an HTTP date. Honor it:

```java
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.*;
import java.time.*;
import java.time.format.DateTimeFormatter;
import java.util.Optional;
import java.util.concurrent.atomic.AtomicInteger;

public class RetryAfter {
    static final Duration MAX_WAIT = Duration.ofMinutes(5);

    // Retry-After is either delay-seconds ("2") or an HTTP date ("Wed, 30 Dec 2026 10:00:00 GMT").
    static Optional<Duration> retryAfter(HttpResponse<?> resp, Clock clock) {
        return resp.headers().firstValue("Retry-After").map(String::trim).map(v -> {
            Duration d;
            if (v.chars().allMatch(Character::isDigit)) {
                d = Duration.ofSeconds(Long.parseLong(v));
            } else {
                var when = ZonedDateTime.parse(v, DateTimeFormatter.RFC_1123_DATE_TIME).toInstant();
                d = Duration.between(clock.instant(), when);
            }
            if (d.isNegative()) d = Duration.ZERO;
            return d.compareTo(MAX_WAIT) > 0 ? MAX_WAIT : d;     // never trust an unbounded wait
        });
    }

    public static void main(String[] args) throws Exception {
        var calls = new AtomicInteger();
        HttpServer server = HttpServer.create(new InetSocketAddress("localhost", 0), 0);
        server.createContext("/api/deals", ex -> {
            if (calls.incrementAndGet() == 1) {
                ex.getResponseHeaders().add("Retry-After", "2");
                ex.sendResponseHeaders(429, -1);
            } else {
                ex.sendResponseHeaders(200, -1);
            }
            ex.close();
        });
        server.start();

        var client = HttpClient.newHttpClient();
        var req = HttpRequest.newBuilder(
                URI.create("http://localhost:" + server.getAddress().getPort() + "/api/deals")).build();
        long start = System.nanoTime();
        for (int attempt = 1; attempt <= 3; attempt++) {
            var resp = client.send(req, HttpResponse.BodyHandlers.discarding());
            System.out.printf("t=%.1fs attempt %d -> %d%n", (System.nanoTime() - start) / 1e9, attempt, resp.statusCode());
            if (resp.statusCode() != 429) break;
            Duration wait = retryAfter(resp, Clock.systemUTC()).orElse(Duration.ofSeconds(1));
            System.out.println("         waiting " + wait.toSeconds() + " s as asked");
            Thread.sleep(wait);
        }
        server.stop(0);
    }
}
```

```
t=0.0s attempt 1 -> 429
         waiting 2 s as asked
t=2.1s attempt 2 -> 200
```

Three details matter more than the parsing:

- **Pause the key, not the request.** A 429 means "this budget is empty". If only the request that got it waits, the other 30 workers keep calling the same tenant's account and collect 30 more 429s. Pause the whole bucket for that key until the time `Retry-After` gives, and share the pause between workers (a Redis key with a TTL works). Some providers penalize clients that keep calling after a 429.
- **Cap the wait.** A bug or a hostile response can say "retry after a week". Cap it, and treat a long wait as a reason to reschedule the job rather than sleep in a worker.
- **Retries cost quota.** Every retry is another call against the same limit. Use backoff with jitter when there's no `Retry-After` ([reliability patterns](info:reliability-patterns)), and a retry budget per job. Some providers also send headers with the remaining quota; read them and slow down *before* you hit zero.

For AI features, there's one more rule: an agent shouldn't be the thing that retries. If a tool call is rate-limited, the tool should wait a bounded time or return a clear result ("The CRM is rate-limiting requests; try again in about 40 seconds"), not throw an error that the model "fixes" by calling the tool again in a tight loop. [Retry-After](https://balaji1202.github.io/aiengineering.info/retry-after.html) on aiengineering.info covers the same rule for the model provider's own API.

## Fairness: one tenant can't starve the others

Suppose all API calls go into one queue, first in, first out. Acme just connected their CRM and queued 300 calls to import their history. Globex's user asks the assistant about a deal, which needs 5 calls. With FIFO, Globex's calls wait behind all of Acme's. That's **head-of-line blocking**, and it's the noisy-neighbor problem from [tenant isolation](info:tenant-isolation#noisy-neighbors) in a new place.

The fix is to queue per tenant and take turns: **round-robin** across the tenants that have work. Each tenant gets an equal share of the global budget when everyone is busy, and a lone tenant can still use all of it.

Here is a simulation on a fake clock. The provider allows 10 calls per second for our whole app and 3 per second per tenant, except Initech, whose plan only allows 1 per second, which we don't know about. Acme has 300 calls queued, Globex 5, Initech 10:

```java
import java.util.*;

public class FairScheduler {
    // A token bucket on a simulated clock (milliseconds).
    static class TokenBucket {
        final double capacity, perSecond;
        double tokens;
        long last, pausedUntil;

        TokenBucket(double capacity, double perSecond) {
            this.capacity = capacity; this.perSecond = perSecond; this.tokens = capacity;
        }
        boolean ready(long now) {
            tokens = Math.min(capacity, tokens + (now - last) * perSecond / 1000.0);
            last = now;
            return now >= pausedUntil && tokens >= 1;
        }
        void take() { tokens -= 1; }
        void pause(long until) { pausedUntil = Math.max(pausedUntil, until); tokens = 0; }
    }

    record Call(String tenant, int n) {}

    // The provider: 10 calls/s for our whole app, 3/s per tenant, but Initech's plan allows only 1/s.
    static class Provider {
        final Map<String, Deque<Long>> recent = new HashMap<>();
        int status(String tenant, long now) {
            int limit = tenant.equals("initech") ? 1 : 3;
            Deque<Long> q = recent.computeIfAbsent(tenant, t -> new ArrayDeque<>());
            while (!q.isEmpty() && q.peekFirst() <= now - 1000) q.removeFirst();
            if (q.size() >= limit) return 429;                    // with Retry-After: 1
            q.addLast(now);
            return 200;
        }
    }

    static void run(String name, boolean fair) {
        Map<String, Deque<Call>> queues = new LinkedHashMap<>();
        List<Call> fifo = new ArrayList<>();
        int[][] work = {{0, 300}, {1, 5}, {2, 10}};               // acme backfill, globex, initech
        String[] names = {"acme", "globex", "initech"};
        for (int[] w : work)
            for (int i = 0; i < w[1]; i++) {
                Call c = new Call(names[w[0]], i);
                fifo.add(c);
                queues.computeIfAbsent(c.tenant(), t -> new ArrayDeque<>()).add(c);
            }
        Deque<Call> fifoQueue = new ArrayDeque<>(fifo);

        var global = new TokenBucket(10, 10);
        Map<String, TokenBucket> perTenant = new HashMap<>();
        for (String t : names) perTenant.put(t, new TokenBucket(1, 3));   // no burst: stay inside a 1 s window
        var provider = new Provider();
        Map<String, Long> doneAt = new TreeMap<>();
        Map<String, Integer> throttled = new TreeMap<>();
        Deque<String> ring = new ArrayDeque<>(queues.keySet());

        for (long now = 0; doneAt.size() < names.length; now += 10) {
            while (global.ready(now)) {
                Call call = null;
                if (fair) {                                       // round-robin over tenants with work
                    for (int i = 0; i < ring.size() && call == null; i++) {
                        String t = ring.pollFirst();
                        ring.addLast(t);
                        if (!queues.get(t).isEmpty() && perTenant.get(t).ready(now)) call = queues.get(t).pollFirst();
                    }
                } else if (!fifoQueue.isEmpty() && perTenant.get(fifoQueue.peekFirst().tenant()).ready(now)) {
                    call = fifoQueue.pollFirst();                 // FIFO: the head blocks everyone
                }
                if (call == null) break;
                String tenant = call.tenant();
                global.take();
                perTenant.get(call.tenant()).take();
                if (provider.status(call.tenant(), now) == 429) {
                    throttled.merge(call.tenant(), 1, Integer::sum);
                    perTenant.get(call.tenant()).pause(now + 1000);   // honor Retry-After for this tenant only
                    if (fair) queues.get(call.tenant()).addFirst(call); else fifoQueue.addFirst(call);
                } else if ((fair ? queues.get(call.tenant()).isEmpty()
                                 : fifoQueue.stream().noneMatch(c -> c.tenant().equals(tenant)))) {
                    doneAt.put(call.tenant(), now);
                }
            }
        }
        System.out.println(name + ":");
        doneAt.forEach((t, ms) -> System.out.printf("  %-8s done at %5.1f s, 429s: %d%n",
                t, ms / 1000.0, throttled.getOrDefault(t, 0)));
    }

    public static void main(String[] args) {
        run("FIFO", false);
        run("fair", true);
    }
}
```

```
FIFO:
  acme     done at 101.7 s, 429s: 0
  globex   done at 103.0 s, 429s: 0
  initech  done at 115.1 s, 429s: 9
fair:
  acme     done at 101.7 s, 429s: 0
  globex   done at   1.4 s, 429s: 0
  initech  done at  12.1 s, 429s: 9
```

The simulation is deterministic, so you'll get the same numbers. Acme finishes at the same time either way: its own per-tenant limit (3 per second, so 300 calls take 100 seconds) was always the bottleneck. With FIFO, Globex waited behind Acme's entire import for 103 seconds; with round-robin it was done in 1.4. Fairness cost Acme nothing.

Initech shows the other half of the design. Our bucket assumed 3 per second, the provider said 429, and the scheduler paused only Initech's bucket while everyone else kept going. Nine 429s is still wasteful: the first task makes the bucket learn the real rate.

Real schedulers add to this:

- **Weights.** A plan that pays for faster sync gets two turns per round (weighted fair queuing).
- **Concurrency caps per tenant**, for providers that limit requests in flight or for slow endpoints.
- **Priority lanes**, next.

## Backfills, batching and priority

The biggest consumer of API budget is usually not the users. It's the **initial sync** after a tenant connects (import every deal, every file, years of messages) and periodic re-syncs. Treat that work differently from interactive calls.

**Separate lanes by priority.** In descending order: a user or an agent is waiting; follow-up fetches for incoming [webhooks](info:webhooks); scheduled incremental sync; backfill. Reserve headroom: backfill may only take a token when the bucket is more than, say, half full, so that interactive calls always find tokens. For daily quotas, give backfill a per-day allowance and stop it well before the quota runs out, so a tenant's import doesn't leave their assistant without API access at 4 p.m.

**Use the bulk interfaces.** Many providers offer batch requests (several operations in one HTTP call), bulk export APIs built for large reads, or larger page sizes. Fetching 200 records per page instead of 20 is ten times fewer calls against a per-call limit. Ask only for the fields you need.

**Sync incrementally.** After the backfill, ask for "changed since my last cursor" instead of re-reading everything, and prefer webhooks over polling where the provider supports them.

**Make backfill resumable.** A backfill runs for hours and will be interrupted by deploys, 429s and expired tokens. Store its cursor (the last page token or `updated_at` it finished) after each page, so it resumes rather than restarts. It's a [job](info:job-worker) with a checkpoint, run with a lease ([workers and leases](info:workers-leases)) so only one worker drives each tenant's backfill.

**Cache what you read.** Two agent runs in the same tenant asking for the same Slack channel within a minute don't need two API calls. A short-lived cache, keyed with the tenant as in [tenant isolation](info:tenant-isolation), saves budget. Mind the freshness: a user who just edited a deal expects to see the edit.

**Measure per key.** Calls, 429s and remaining quota per provider and per tenant. Alert on a tenant approaching a daily quota, and on 429 rates rising. These tell you when to ask a provider for a higher limit, which many will grant to an app with a good reason and a history of well-behaved traffic.

## Summary

- Every provider limit has a key: per customer account, per your app, per method, per second or per day. A call must fit in every budget that applies; model each as a token bucket shared by all workers.
- Set buckets slightly under documented limits; windows and clocks never line up exactly.
- On 429, honor `Retry-After` (seconds or an HTTP date), pause the whole key across workers, cap the wait, and count retries against the budget. Agent tools return a clear rate-limited result instead of letting the model retry.
- Queue per tenant and schedule round-robin (or weighted), so one tenant's import can't block another's interactive request.
- Put interactive work, webhook follow-ups, sync and backfill in priority lanes with reserved headroom; use bulk APIs, incremental sync, resumable cursors and short tenant-scoped caches.
