# A rate limiter as a service

In [Rate limiting](info:rate-limiting) you built a token bucket in Redis for one service: a Lua script that admits a request or answers `429`. A design interview asks for the same idea at company scale: millions of clients, dozens of services, hundreds of gateway instances, several regions, and a clear answer to the question nobody asks about a single service's limiter: **what happens when the limiter itself is down?**

The client's side of this contract is simple: on `429 Too Many Requests`, read `Retry-After` and back off. This design is about the side that sends them.

## Requirements

**Functional:**

- Limit requests per **key** (API key, user, tenant, or IP as a fallback) per **rule** (endpoint and tier): `/search` 100 per minute on the free tier, 1,000 on paid.
- Allow short bursts above the steady rate.
- Answer `429` with `Retry-After` and `RateLimit-*` headers.
- Change rules without a deploy.

**Non-functional:**

- Adds **1 to 2 ms at most** to a request.
- **Highly available**: the limiter must never take the API down with it.
- **Accurate enough**, not exact: a few percent over the limit for a few seconds is acceptable.
- Works across many gateway instances and regions; observable; cheap.

**Questions to ask first:** what's being limited (requests, bytes, or cost, such as tokens of an LLM call)? Per which key? Is it protecting the backend from overload, or protecting the business from abuse? That last answer decides the failure behavior, as we'll see.

## Estimates

Assume **1 million requests per second** at peak across the fleet and **10 million active keys**.

| Quantity | Estimate |
|---|---|
| Limiter decisions | 1M/s, one per request |
| Redis capacity | ~100,000 simple operations/s per shard |
| Shards needed (one call per request) | ~10, plus replicas |
| State | 10M keys × ~100 B ≈ **1 GB** |
| Latency budget | one in-datacenter round trip ≈ 0.5 to 1 ms |

The conclusion: the state is tiny and fits in memory anywhere. The hard parts are the **call rate** (a million decisions per second, all on the hot path of every request) and the **latency budget**. Both push toward not calling the central store on every request.

## API

The limiter is called by gateways, not by end users. Its internal API is a single decision:

```text
POST /v1/decide   {"key": "tenant:4711", "rule": "search", "cost": 1}
  -> 200 {"allowed": true, "remaining": 41, "reset_ms": 1800}
  -> 200 {"allowed": false, "remaining": 0, "retry_after_ms": 600}
```

In practice this "API" is often a library inside the gateway that runs a Lua script on Redis, rather than an HTTP hop. `cost` lets expensive calls count for more than one request.

What the client sees:

```text
HTTP/1.1 429 Too Many Requests
Retry-After: 1
RateLimit-Limit: 100
RateLimit-Remaining: 0
```

Honest clients use these headers to back off with jitter ([Reliability patterns](info:reliability-patterns)). Dishonest ones keep hammering, which is why denials must also be cheap.

## The core decision: where the counter lives

You already know the algorithms from [Rate limiting](info:rate-limiting): fixed window (cheap, up to 2x the limit at a window boundary), sliding window (accurate, more state), token bucket (steady rate plus bursts, the usual choice for APIs). The design question at scale is different: **where is the bucket, and who updates it?**

### A. A local limiter in each gateway

Each of `N` gateway instances enforces `limit / N` in memory. No network hop, no shared state, nothing to fail. But it's only accurate when the load balancer spreads each client's requests evenly, which it doesn't (keep-alive connections stick to one instance). And when `N` changes during autoscaling, every limit changes with it.

### B. A central store, one call per request

Every decision is one atomic Lua script on the Redis shard that owns the key. This is exactly what you built in [Rate limiting](info:rate-limiting), and it's exact. It costs one round trip per request (about 1 ms) and puts a million calls per second on Redis. The atomicity is what makes it correct: a read-then-write version lets concurrent requests read the same count and all pass.

### C. Hybrid: a local token cache that borrows from the center

Each gateway keeps a small local bucket per hot key and **borrows tokens in batches** (say 10) from the central bucket. Most requests spend a local token without any network call. When the local supply runs out, the gateway borrows another batch.

- Central calls drop by about the batch size: 1M/s becomes ~100,000/s with batches of 10, which is one or two shards instead of ten.
- The cost is accuracy. Tokens a gateway borrowed but hasn't spent are invisible to the others. A client whose requests land on several gateways can be denied a bit early on one while another still holds unspent tokens, and if borrowed tokens live too long, a client can burst above its limit by up to `batch × gateways holding tokens`. Expire borrowed tokens after a second or so to bound this.

**The usual production answer is C**, with B for low-volume, high-value limits (login attempts, expensive exports) where exactness matters more than a round trip. Say the bound out loud: "a client can exceed its limit by at most 10 requests per gateway, for at most one second."

## Data model

The rules live in a small, versioned store; the counters live in Redis:

```text
rules:   (rule_id, match: route + method, tier, rate_per_s, burst, cost_field, version)
bucket:  key "rl:{tenant:4711}:search" -> hash {tokens, last_refill_ms}, TTL = time to refill fully
```

The braces in the Redis key are a hash tag: everything for one key and rule lands on one shard. The TTL makes idle keys disappear on their own, which keeps memory at the size of the *active* key set. Shard by a hash of the key ([Consistent hashing](info:consistent-hashing)), so adding a shard moves only a slice of the keys, and a moved key simply starts with a full bucket.

## Architecture

![Rate limiter service architecture](rate-limiter-service-architecture.svg)

- **Gateways** identify the client (API key first, user next, IP last), find the matching rules, and decide from the local token cache.
- The **limiter store** is a set of Redis shards running the token-bucket script. Gateways borrow batches from it.
- The **rule store** pushes versioned rule sets to gateways, which hot-reload them; a bad rule set can be rolled back like a deploy.
- Every decision increments **metrics**: allowed, denied, and near the limit, per rule. Sampled denial logs show who's being limited and why.

## Deep dives

**Multiple regions.** A strictly global limit needs a cross-region round trip (70 to 150 ms) per decision, which nobody accepts. Three practical options:

- **Split the limit**: each region gets a share. Simple; unfair when a client's traffic is concentrated in one region.
- **Sync asynchronously**: each region limits locally and exchanges counts every second or so. The client can exceed the global limit by about one sync interval's worth of traffic.
- **Home region per key**: route each key's decisions to one region. Exact, but adds latency for clients far from home.

Pick one and state the error bound.

**Identification.** IPs behind a corporate NAT are shared by thousands of users, and `X-Forwarded-For` is trivially spoofed unless you take it only from your own proxies. Limit by authenticated identity whenever there is one.

**Cost-based and concurrency limits.** Requests aren't equal. A search over a year of data costs more than one over a day, and an LLM call costs tokens. Charge `cost` against the bucket. For long requests, also limit **concurrency** (in-flight requests per key), which a rate limit alone doesn't cap.

**Cardinality.** Keys × rules multiply. A rule keyed by IP during an attack can create millions of buckets; TTLs and a cap on new keys per second keep memory bounded.

## Failure modes

What happens when Redis is unreachable is the most interesting question in this design. The answer depends on what the limit protects:

- **Protecting the backend from overload:** **fail open**, but not blindly. Fall back to the local limiter (`limit / N`), which is inaccurate but still sheds a flood, and alert loudly.
- **Protecting against abuse or cost** (login attempts, password resets, paid API calls): **fail closed**, or fall back to a strict local limit.

Either way, call the store with a **timeout of a few milliseconds** and wrap it in a **circuit breaker**, so a slow Redis doesn't add seconds to every request. [Surviving a Redis outage](info:redis-outage) measured what happens without that protection: almost half of requests errored and the database was flooded, while the hardened path had no errors.

| Failure | Effect | Mitigation |
|---|---|---|
| Redis shard down | Decisions for its keys can't be made centrally | Breaker opens; local fallback limiter; fail open or closed per rule |
| Redis slow | Every request waits | Timeout of a few ms; breaker |
| Bad rule pushed | Everyone gets `429` (or nobody does) | Versioned rules, validation, staged rollout, quick rollback |
| Gateway restarts | Its borrowed tokens vanish | Harmless: they expire centrally |
| Hot key (one huge tenant) | One shard overloaded | Local token cache absorbs it; larger batches for that key |

## Trade-offs

- **Accuracy vs. latency:** a central call per request is exact; a local cache is fast and approximately right.
- **Fail open vs. fail closed:** availability of the API vs. protection from abuse.
- **Global exactness vs. regional independence:** cross-region calls vs. a bounded overshoot.
- **Fixed window vs. token bucket:** the cheapest state vs. honest burst handling.

## In the interview

**The first five minutes.** Ask what's limited and why (overload or abuse), per which key, and the fail-open/fail-closed policy. State the numbers: 1M decisions per second, 10M keys, about 1 GB of state. Say the conclusion: "the state is tiny; the challenge is a million decisions a second inside a 1 ms budget, and staying up when the limiter's store doesn't."

**A 45-minute plan.** In minutes: requirements, keys and the fail-open policy question (0 to 5); the numbers and the algorithm choice (5 to 12); where the counter lives: local, central or hybrid, the core decision (12 to 20); the rule store, headers and the architecture drawing (20 to 26); deep dives on atomicity, multi-region and limiter outages (26 to 38); failure modes and trade-offs (38 to 43); questions (43 to 45).

**Three deep dives to expect:**

1. Algorithm choice, and why the update must be atomic (Lua in Redis).
2. Central vs. local vs. hybrid, with the error bound of the hybrid.
3. Redis goes down: what does the API do?

**Trade-offs to name:** fail open vs. closed, accuracy vs. latency, per-region vs. global limits.

**Common mistakes:**

- A read-modify-write in application code (`GET`, compare, `SET`), which lets concurrent requests through.
- Making every request wait on a network call with no timeout or fallback.
- Limiting by IP only.
- Forgetting the client side: `Retry-After` and jittered backoff.

## Summary

- At scale, the question isn't the algorithm but where the bucket lives: in each gateway, in a central store, or both.
- A hybrid that borrows tokens in batches cuts central load by the batch size, at the cost of a bounded overshoot you should state.
- The central update must be atomic; a Lua script on the shard that owns the key does it.
- Decide failure behavior per rule: fail open with a local fallback to protect capacity, fail closed to protect against abuse; always with a short timeout and a breaker.
- Global limits across regions are approximate by nature; pick split, async sync, or a home region, and name the error.
