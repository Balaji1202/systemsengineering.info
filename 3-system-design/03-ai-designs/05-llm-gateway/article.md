# Design: an LLM gateway

Once a company has more than a few AI features, the same problems turn up in every team: where to keep the provider API keys, what to do when the provider returns 529, who spent $40,000 last Tuesday, and whether prompts with customer data are being logged in plain text. The usual answer is a **gateway**: one internal service that every model call passes through.

The prompt:

> Design a central gateway that all teams in a company use to call LLM providers. It should handle routing and fallbacks, rate limits, caching, per-team cost, and logging with redaction.

You know the shape from API gateways and reverse proxies: a thin layer that authenticates, limits and forwards. An LLM gateway adds three twists. Requests last seconds to minutes and stream. Their cost is measured in tokens, which aren't known until the response ends. And the payloads are the most sensitive text in the company.

The [assistant platform](info:ai-assistant-platform), [support bot](info:rag-support-bot) and [action agent](info:action-agent) all assumed this service exists. aiengineering.info covers the caller's side: [fallbacks](https://balaji1202.github.io/aiengineering.info/fallbacks.html), [cost](https://balaji1202.github.io/aiengineering.info/cost.html), [latency](https://balaji1202.github.io/aiengineering.info/latency.html) and [prompt caching](https://balaji1202.github.io/aiengineering.info/prompt-caching.html).

## Requirements

**Functional:**

- One API for all teams, close to the providers' own request format, with streaming.
- **Authentication per team** (or per service), so every call is attributed.
- **Model aliases:** a team asks for `support-default`; the gateway maps it to a specific provider model version.
- **Routing and fallbacks** across models, providers and regions.
- **Quotas:** requests and tokens per minute per team; daily and monthly budgets in dollars.
- **Caching:** pass-through for provider prompt caching; an optional exact-response cache.
- **Usage and cost** per team, model and feature, for dashboards and chargeback.
- **Logging** with redaction of personal data; full payloads only where policy allows.
- **Data policy:** which data classes may go to which providers and regions.

**Non-functional:**

- **Availability higher than any single provider.** The gateway is on the path of every AI feature; if it's down, they all are.
- **Low overhead:** a few milliseconds added at p99, against provider latencies of hundreds of milliseconds to minutes.
- **Provider keys never leave the gateway.**
- **Fairness:** one team's batch job can't starve another team's customer-facing feature.

## Estimates

Assumptions: 60 teams; 100 requests per second on average and 500 at peak; a request streams for 15 seconds on average (long outputs, thinking, agent steps); 6,000 input tokens and 500 output tokens per request; a request and its response together are about 30 KB.

- **Concurrency:** by [Little's law](info:latency-throughput-queueing), 500 requests/s × 15 s = **7,500 streams open at peak**. An I/O-bound proxy holding thousands of long connections calls for [virtual threads](https://balaji1202.github.io/java.info/virtual-threads.html) or an event loop, not a pool of 200 threads.
- **Requests per day:** 100 × 86,400 ≈ **8.6 million**.
- **Tokens:** 8.6 M × 6,000 ≈ **52 billion input tokens per day**. At $2 per million input tokens (the mid-tier list price aiengineering.info quotes for December 2026; prices change), that's about $100,000 a day before caching. Attributing and capping it is the gateway's main business reason.
- **Peak token rate:** 500 × 6,000 = 3 million input tokens per second, 180 million per minute. Provider rate limits are per organization and model; the gateway must share them among teams.
- **Logging:** 8.6 M × 30 KB ≈ **260 GB per day** of full payloads. Metadata only (team, model, tokens, latency, status) is about 1 KB per request, under 10 GB a day. So: always log metadata, and log payloads only by sampling or per-team opt-in, redacted, with short retention.
- **Usage events:** 100 per second on average. Easy for Kafka.

Conclusions: the gateway is a **concurrency** problem, not a compute one; **token admission and cost attribution** are its core job; and full payload logging is a data-governance decision, not a default.

## API

The data plane mirrors the provider API, so teams can use the provider's own SDK by changing its base URL:

```text
POST /v1/messages                   (provider-shaped body; model may be an alias)
  Authorization: Bearer <team key or workload identity token>
  X-Feature: support-bot            (attribution below the team level)
  X-Priority: interactive | batch
  -> the provider's response, streamed as SSE; plus headers:
     X-Gateway-Model: the concrete model that served it
     X-Gateway-Request-Id
```

The control plane is a separate, ordinary API for administrators and dashboards:

```text
PUT  /admin/teams/{team}/quotas  {tokensPerMinute, dailyBudgetUsd, ...}
PUT  /admin/routes/{alias}       {targets: [{provider, model, weight}], fallbacks: [...]}
GET  /usage?team=support&from=2026-12-01&groupBy=model,feature
```

## The core decision

**Admit requests on tokens: reserve before the call, reconcile after.**

A request-per-minute limit is easy and useless here: one request can be 200 tokens or 200,000, and provider limits and costs are in tokens. But output tokens are known only when the response ends, and the gateway must decide before sending.

So it **reserves** what the request could use (its input tokens, counted before sending, plus its `max_tokens`), admits it if the team's counter stays under the limit, and **reconciles** when the response ends, replacing the reservation with the actual usage the provider reports. The counter lives in Redis, one key per team per minute, as in [rate limiting](info:rate-limiting):

```java
/** Before the call: reserve input tokens + max_tokens. Returns the key, or null if over the limit. */
String reserve(String team, long tokens) {
    String key = key(team);                               // "w13:tpm:<team>:<minute>"
    long used = redis.incrBy(key, tokens);
    redis.expire(key, 120);
    if (used > limitPerMinute) {
        redis.decrBy(key, tokens);                        // give it back: request rejected
        return null;
    }
    return key;
}

/** After the call: replace the reservation with what the provider reported. */
void reconcile(String key, long reserved, long actual) {
    redis.incrBy(key, actual - reserved);
}
```

With a limit of 100,000 tokens per minute and requests reserving 38,000 each (30,000 input plus `max_tokens` of 8,000):

```
third request admitted? false
counter after reconcile: 62100
retry admitted? false
smaller request admitted? true, counter 99100
```

The third request is rejected because the two in flight *might* use 76,000. Once they finish having used 62,100, there's room again. A real implementation uses a Lua script so the increment and the check are atomic, and a sliding window instead of fixed minutes.

The same pattern runs at three levels: **team limits** that the company sets, **a global limit per provider and model** that keeps the whole company under the provider's limit ([external rate limits](info:external-rate-limits)), and **dollar budgets**. Budgets are checked against a slightly stale total from metering (a reservation in dollars per request plus the reconciled spend), so they can overshoot by a few seconds of traffic. That's acceptable for a daily budget, and it means the budget check never blocks on the analytics pipeline.

Two consequences shape the rest of the design. Teams should set `max_tokens` realistically, because an oversized one wastes their reservation; and the gateway must **always reconcile**, even when the stream fails or the client disconnects halfway, or counters drift upward until teams get rejected for tokens they never used.

## Data model

Configuration (small, read-mostly, in Postgres, cached in every gateway instance):

- `teams` (id, owner, cost center), `api_keys` (hash of the key, team, scopes, expiry).
- `quotas` (team, tokens per minute per model class, daily and monthly budget, priority).
- `routes` (alias → ordered targets with weights and fallback conditions; a version number).
- `data_policies` (data class → allowed providers and regions; redaction rules).
- `prices` (provider, model, token type → price, valid from date). Prices change, so cost is computed with the price valid at the time of the request.

Usage (append-only, high volume): one **usage event** per request with team, feature, alias, concrete model, input, output, cache-read and cache-write tokens, latency, status and fallback flag. Events go to Kafka, are aggregated per minute and per day ([streaming aggregation](info:streaming-aggregation)), and land in an analytics store for dashboards and chargeback.

## Architecture

![LLM gateway architecture](llm-gateway-architecture.svg)

The design splits into a **data plane** and a **control plane**.

- **Gateway instances** (the data plane) are stateless and many, spread over three zones behind a load balancer. For each request: authenticate the key from a local cache, apply the data policy and redaction, reserve tokens in **Redis**, resolve the alias to a target, forward and stream the response back, reconcile tokens, and emit a usage event and a log record. Everything after the response is asynchronous.
- The **control plane** owns configuration (teams, quotas, routes, keys, policies) and pushes it to the instances, which keep working with their last copy if the control plane is down.
- **Usage events** flow through Kafka to **metering**, which computes cost per team, feature and model, and feeds dashboards, alerts ("support has used 80% of today's budget") and the budget check.
- The **log pipeline** redacts and samples payloads before they reach a **log store** with short retention and audited access.

Nothing in the request path depends synchronously on anything except Redis and the provider, and Redis has a fallback (see failure modes).

## Deep dives

### Routing and fallbacks

An alias maps to an ordered list of targets: `support-default` → model X at provider A (weight 100), fallback model X in another region, then fallback model Y. The rules from [fallbacks](https://balaji1202.github.io/aiengineering.info/fallbacks.html) apply, enforced centrally:

- **Fall back only on errors another target could fix:** 5xx, overloaded, timeouts, connection errors. A 400 or 401 fails everywhere; falling back hides the bug. A provider **429** means the company's limit for that model is exhausted: another model may help briefly, but sustained 429s are a capacity problem.
- **Circuit breakers per target:** when a target's error rate or latency crosses a threshold, stop sending to it for a while and probe it gently ([reliability patterns](info:reliability-patterns)).
- **Before the first byte only.** Once the gateway has streamed tokens to the client, it can't silently switch to another model mid-answer. It ends the stream with an error event, and the client decides whether to retry.
- **Fallbacks have costs:** a different model has a different prompt cache (the first calls pay full price), may need different prompts, and gives different quality. Every model in a route must pass the team's eval before it's added ([eval platform](info:eval-platform)), and the `X-Gateway-Model` header and usage event record which one served.
- **Aliases point at pinned versions.** Moving `support-default` to a new model version is a release: a route change with a version number, rolled out gradually, with the previous version one click away ([deployment strategies](info:deployment-strategies)).

### Fairness and priorities

Provider limits are shared, so the gateway has to decide who gets them under pressure:

- **Two priority classes.** Interactive requests (a customer is waiting) and batch requests (nightly evals, backfills, summarization jobs). When the global token budget for a model is above, say, 80%, batch requests are rejected with `429` and a `Retry-After`, or queued, while interactive ones continue.
- **Batch belongs elsewhere.** Work nobody waits for should use the providers' batch APIs, which are cheaper and don't consume the interactive limits ([cost](https://balaji1202.github.io/aiengineering.info/cost.html)). The gateway can offer a batch endpoint that wraps them.
- **Per-team concurrency caps** in addition to token limits, so one team's slow agent loops can't hold all 7,500 connection slots.

Teams here are internal tenants, and the same isolation questions apply as in a SaaS product: noisy neighbors, quotas, and keeping one tenant's data away from another ([tenant isolation](info:tenant-isolation)).

### Caching

- **Provider prompt caching** is the big saving and costs the gateway nothing, as long as it doesn't break it. A gateway that injects a request id or a timestamp at the *start* of the system prompt makes every prefix unique and destroys every team's cache hits. Anything the gateway adds goes at the end, or in headers.
- **Exact-response cache:** key = hash of the concrete model version and the full request (messages, tools, parameters). Opt-in per team, **scoped per team** (never shared across teams, since a response may contain data the other team must not see), with a TTL. Useful for deterministic, repeated calls such as classification of identical inputs; useless for conversations.
- **Semantic caching** belongs in the application, if anywhere, because only the application knows when two different questions can safely share an answer ([semantic caching](info:semantic-caching) explores the risks).

### Logging and redaction

Prompts hold customer messages, documents and tool results. The gateway is the natural place for policy, and the most dangerous place to be careless.

- **Metadata always, payloads by policy.** Team, model, tokens, latency, status and errors for every request; full payloads only for sampled requests or teams that opt in, encrypted, with retention measured in days and access logged.
- **Redaction** of emails, phone numbers, card numbers and the like before payloads are logged. Pattern-based redaction catches structured data and misses names and free-form secrets, so it reduces risk without removing it. Treat redacted logs as still sensitive ([data leakage](https://balaji1202.github.io/aiengineering.info/data-leakage.html)).
- **Redaction before sending** to the provider is a different, harder decision: it changes what the model sees ("refund [EMAIL]") and can break the feature. Prefer controlling *where* data goes (data classes mapped to approved providers and regions) over rewriting it.
- **Tracing:** the gateway adds a span to the caller's trace, so a slow agent step shows whether time went to the queue, the gateway or the provider ([tracing](https://balaji1202.github.io/aiengineering.info/tracing.html)).

### Cost attribution

Every usage event carries team, feature and concrete model, and the token counts by type (input, output, cache read, cache write), because they're priced differently. Metering multiplies by the price **valid on that day**, from a versioned price table. Dashboards show cost per team, per feature and per successful task (the number that matters; see [cost](https://balaji1202.github.io/aiengineering.info/cost.html)); alerts fire at budget thresholds; the monthly report feeds chargeback. The gateway's reconciled token counts and the provider's invoice will differ slightly; reconcile monthly and investigate a gap above a percent or two.

## Failure modes

| Failure | What happens | Response |
|---|---|---|
| Gateway instance crashes | Its open streams fail | Clients retry; many instances in several zones; reservations expire with the minute key |
| Whole gateway down | Every AI feature fails | Multi-zone, stateless, no synchronous dependency on the control plane; rehearse it |
| Redis down | No token admission | Fail open to local, per-instance limits (global limit ÷ instances) for a short time; alert |
| Control plane down | No config changes | Instances keep the last pushed config |
| Provider outage | Errors on a target | Circuit breaker; fallback targets in the route |
| Provider slow | Streams pile up, concurrency rises | Per-target timeouts; per-team concurrency caps; shed batch first |
| Company-wide provider 429 | Everyone throttled | Global limits per model; batch shed first; capacity request to the provider |
| Reconciliation missed | Counters drift up | Reconcile in `finally`, including on disconnects; minute keys expire anyway |
| Gateway breaks prompt caching | Costs jump silently | Never add per-request content to the prefix; alert on cache-read ratio per team |
| Payload logs leak | Sensitive data exposed | Metadata by default; redaction, encryption, short retention, access audit |

## Trade-offs

- **Central gateway or client libraries.** A library in every service avoids an extra hop and a shared point of failure, but can't enforce company-wide limits, hold provider keys centrally or produce consistent usage data. Most companies end up with the gateway, built to be very boring and very available.
- **Provider-shaped API or a unified one.** Mirroring the provider API lets teams use official SDKs and new features on day one; a unified schema makes switching providers easier and lags behind every provider. Mirroring plus aliases is the common compromise.
- **Strict or approximate limits.** Atomic, exact limits need a central store on every request; approximate ones (local counters synced periodically) survive Redis failures. Token budgets tolerate small overshoot.
- **Logging depth.** More payload logging makes debugging and evals easier, and makes the log store the company's most sensitive database.
- **Build or buy.** Open-source and commercial gateways exist; the parts you must own regardless are the quota policy, the data policy and the cost data.

## In the interview

Use the same 45-minute pace as in the [assistant platform](info:ai-assistant-platform#in-the-interview): about 8 minutes of requirements and numbers, 15 for the API, core decision and architecture, 15 to 20 for deep dives, and 5 for failure modes and trade-offs.

### The first five minutes

Ask how many teams and requests, how long requests last, whether they stream, which providers, and what data classes go through it. Estimate concurrency with Little's law (thousands of open streams), tokens per day, and payload log volume. Conclude: "it's a concurrency-bound proxy whose real job is token admission, routing and cost attribution, and it must be more available than any provider."

### Three deep dives to expect

1. **Rate limiting on tokens:** reserve and reconcile, global versus team limits, priorities.
2. **Fallbacks:** which errors, mid-stream failures, circuit breakers, prompt cache and quality implications.
3. **Logging and data governance:** what's logged, redaction's limits, retention, provider data policy.

### Trade-offs to name

Gateway versus library; provider-shaped versus unified API; exact versus approximate limits; logging depth versus risk.

### Common mistakes

- Limiting requests per minute instead of tokens.
- Forgetting the gateway must not break prompt caching.
- Logging every prompt in full "for debugging".
- Falling back on 400 errors, or switching models mid-stream.
- A gateway that can't run when its database or config service is down.
- Sizing it by CPU instead of concurrent connections.

## Summary

- The gateway is an I/O-bound proxy for thousands of long streams; size it with Little's law.
- Core decision: admit on tokens by reserving input plus `max_tokens` before the call and reconciling with actual usage after, at team, global and budget levels.
- Split a stateless, multi-zone data plane from a control plane whose config is cached in every instance.
- Fall back only on errors another target can fix, only before the first byte, through pinned and evaluated aliases.
- Protect provider prompt caching; scope any response cache per team.
- Log metadata always and payloads by policy, redacted, encrypted and short-lived; redaction lowers risk but doesn't remove it.
- Attribute cost per team, feature and model with a dated price table.
