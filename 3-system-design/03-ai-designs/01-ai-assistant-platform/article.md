# Design: an AI assistant platform for a company

The visible half of an AI assistant is small: a text box, a streaming answer, a few buttons. This design is everything behind it, and the surprise is where the difficulty lies. It isn't throughput. It's **permissions, safety and cost**.

It's the AI design you're most likely to be asked about, and earlier articles built most of its parts. Part 2 gave you [hybrid search](info:hybrid-search) with [permission filters](info:retrieval-access-control), [resumable streams](info:resumable-streams), [job workers with leases](info:workers-leases) and [sandboxes](info:sandboxing). On the LLM side, aiengineering.info covers the [agent loop](https://balaji1202.github.io/aiengineering.info/agent-loop.html), [RAG](https://balaji1202.github.io/aiengineering.info/rag.html), [approvals](https://balaji1202.github.io/aiengineering.info/approvals.html) and [checkpoints](https://balaji1202.github.io/aiengineering.info/checkpoints.html). Here they come together, following [the design conversation](info:design-conversation).

The prompt:

> Design an internal assistant for a 10,000-person company. It answers questions from internal documents and can act on the user's behalf: create tickets, query dashboards, draft emails.

## Requirements

**Functional:**

- Chat with streamed answers, and conversation history.
- Answers grounded in company documents (wiki, shared drives, tickets), with citations.
- Tools: read-only (search tickets, query a dashboard) and with effects (create a ticket, send an email).
- Feedback on answers (thumbs up or down, a comment).
- Admin controls: which tools exist, who may use them, budgets.

**Non-functional:**

- **Access control.** A user sees only what they could already see in the source systems. This is the requirement that can't be traded away.
- **Safety.** Documents and web pages may contain [prompt injection](https://balaji1202.github.io/aiengineering.info/prompt-injection.html). No destructive or outbound action happens without the user's confirmation.
- **Latency.** First token in under 2 seconds at p95 for simple questions.
- **Reliability.** A closed laptop or a crashed worker doesn't lose a run or repeat a side effect.
- **Cost control.** Per-user and per-run budgets.
- **Auditability.** Every tool call is recorded with the person it acted for.
- **Measured quality.** Answer quality is tested before changes ship and monitored after.
- **Model flexibility.** Providers and models change; switching should be a configuration and evaluation exercise, not a rewrite.

## Estimates

Assumptions: 5,000 daily users (half the company), 10 conversations each, 6 turns per conversation, and on average 2 model calls per turn (one tool round trip). Each call sends about 6,000 input tokens (3,000 of system prompt and tool definitions, 2,000 of retrieved passages, 1,000 of history) and gets 400 output tokens back.

- **Turns:** 5,000 × 10 × 6 = **300,000 per day**. Nearly all of them fall in about 10 working hours: 300,000 / 36,000 s ≈ **8 per second**, and with a peak factor of 3, about **25 per second**, or 50 model calls per second.
- **Concurrency:** a turn streams for about 10 seconds, so by [Little's law](info:latency-throughput-queueing) about 25 × 10 = **250 runs in flight** at peak. Small.
- **Tokens:** 300,000 × 2 × 6,000 = **3.6 billion input tokens per day**, and 300,000 × 2 × 400 = **240 million output tokens**. At peak that's 50 × 6,000 = 300,000 input tokens per second, or 18 million per minute: check that against your provider's rate limits, which are set per organization and model.
- **Cost (illustrative):** at the mid-tier list prices aiengineering.info quotes in December 2026 ($2 per million input tokens, $10 per million output; [prices change](https://balaji1202.github.io/aiengineering.info/choosing-a-model.html)), that's 3,600 × $2 + 240 × $10 = **about $9,600 per day**, roughly $2 per daily user. If the 3,000-token prefix is [prompt-cached](https://balaji1202.github.io/aiengineering.info/prompt-caching.html), half the input tokens are billed at a fraction of the normal price, and the bill drops by roughly a third.
- **Conversation storage:** 300,000 turns × about 8 KB (messages, tool results, stream events) ≈ **2.4 GB per day**. The retention policy, not the disk, decides how much you keep.
- **Document index:** 2 million pages → about 6 million chunks. With 1,024-dimension float32 embeddings (4 KB each), that's 24 GB of vectors plus the chunk text and the index graph: **one Postgres node with pgvector** and a replica, with room to grow ([vector indexes](info:vector-indexes)).

The conclusion: 25 turns per second is nothing for the web tier, and the index fits on one machine. The design drivers are **access control, safety and cost**, in that order. A $200,000-a-month bill is a requirement, not a detail.

## API

The chat UI talks to a small API. A message doesn't return the answer: it starts a **run**, and the answer arrives on a stream the client can reconnect to.

```text
POST /conversations                          -> 201 {id}
POST /conversations/{id}/messages {text}     -> 202 {runId}
GET  /runs/{runId}/events                    -> SSE stream; send Last-Event-ID to resume
POST /runs/{runId}/cancel                    -> 202
POST /approvals/{id}/decision {decision, reason}
POST /messages/{id}/feedback {rating, comment}
```

The events are typed: `token`, `tool_started`, `tool_finished`, `approval_needed`, `citation`, `done`, `error`. Each carries a sequence number that becomes the SSE event id, so a client that reconnects with `Last-Event-ID: 41` gets event 42 onward ([resumable streams](info:resumable-streams)).

## The core decision

**The model is untrusted, and the user's identity is the security boundary.**

Concretely, the model never holds a credential and never decides what it may access. Every retrieval and every tool call runs **as the user**, through code the model can't change:

- Retrieval filters by the user's permissions *inside* the query, before ranking ([retrieval access control](info:retrieval-access-control)). The model never sees a passage the user couldn't open.
- Connectors to ticketing, email and calendars use **per-user OAuth tokens** ([OAuth](info:oauth-pkce), [SaaS OAuth tokens](info:saas-oauth-tokens)), not one service account that can read everything. A shared account turns every prompt injection into a company-wide data leak.
- Each run gets a **capability**: the tools of its agent profile intersected with what the user may do, with limits (steps, tokens, time). The harness checks it on every call.

The alternative, putting "only show the user documents they're allowed to see" in the system prompt, fails the first time a document says otherwise. Instructions to a model are not access control ([least privilege](https://balaji1202.github.io/aiengineering.info/least-privilege.html)).

The second decision follows from the first and from the reliability requirement: **a run is a durable job, not an HTTP request.** The request creates it, a worker executes it, and the client watches it. A closed tab, a deploy or a crashed worker doesn't lose it.

## Data model

Postgres holds the run state. The interesting tables:

```sql
CREATE TABLE runs (
    id              uuid PRIMARY KEY,
    conversation_id uuid NOT NULL,
    user_id         text NOT NULL,              -- the human the run acts for
    agent_profile   text NOT NULL,              -- which tools it may use
    status          text NOT NULL CHECK (status IN
                        ('queued', 'running', 'waiting_approval', 'done', 'failed', 'cancelled')),
    budget_tokens   int  NOT NULL,
    used_tokens     int  NOT NULL DEFAULT 0,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE run_events (                       -- what the UI streams, and replays on reconnect
    run_id  uuid   NOT NULL REFERENCES runs,
    seq     bigint NOT NULL,                    -- becomes the SSE event id
    type    text   NOT NULL,                    -- token, tool_started, approval_needed, done ...
    payload jsonb  NOT NULL,
    PRIMARY KEY (run_id, seq)
);

CREATE TABLE tool_calls (
    run_id          uuid NOT NULL REFERENCES runs,
    step            int  NOT NULL,
    tool            text NOT NULL,
    effect          text NOT NULL CHECK (effect IN ('read', 'external', 'irreversible')),
    args            jsonb NOT NULL,
    idempotency_key text NOT NULL UNIQUE,       -- run_id + step: a retried step reuses it
    status          text NOT NULL,
    result          jsonb,
    PRIMARY KEY (run_id, step)
);

CREATE TABLE approvals (
    id         uuid PRIMARY KEY,
    run_id     uuid NOT NULL,
    step       int  NOT NULL,
    action     jsonb NOT NULL,                  -- the exact action, from tool_calls.args
    status     text NOT NULL DEFAULT 'pending',
    decided_by text,
    decided_at timestamptz,
    expires_at timestamptz NOT NULL,
    FOREIGN KEY (run_id, step) REFERENCES tool_calls
);
```

Three details carry weight. `tool_calls.effect` classifies every tool, and the policy depends on it. The idempotency key is derived from run and step, so a replayed step sends the same key to the ticketing system ([Reliability patterns](info:reliability-patterns)). And `approvals.action` stores the exact action, not the model's summary of it.

The document side is the schema from [retrieval access control](info:retrieval-access-control): chunks with text, embedding, source, and the list of principals (users and groups) allowed to read them. Conversations and messages are ordinary tables keyed by user.

## Architecture

![AI assistant platform architecture](ai-assistant-platform-architecture.svg)

Follow a question through it:

1. The **web UI** sends the message. The **API gateway** authenticates the user through company SSO ([OIDC](info:oidc)), applies [rate limits](info:rate-limiting) and checks the user's daily budget.
2. The **run service** writes a `runs` row and enqueues it. It returns the run id at once; the UI opens the event stream.
3. An **agent worker** claims the run with a lease ([workers and leases](info:workers-leases)) and runs the harness loop: call the model, execute the tools it asks for, append results, repeat. After each step it writes a checkpoint and events.
4. Model calls go through the **LLM gateway**, which holds the provider keys and handles routing, fallbacks and per-team cost ([LLM gateway](info:llm-gateway)).
5. Tool calls go through the **tool policy** layer. Read-only tools run directly. Tools with external effects need the user's approval with the exact action shown. Code execution goes to a **sandbox** with no network and no secrets ([sandboxing](info:sandboxing)).
6. The **retrieval service** runs hybrid search over the **index**, filtered by the user's principals.
7. Separately, the **ingestion** pipeline pulls from wiki, drives and ticketing, chunks and embeds changed content, and syncs permissions ([ingestion pipelines](info:ingestion-pipelines)).
8. Every step emits traces, cost and audit records to **observability**.

## Deep dives

### Permissions, end to end

Write the permission path out, because interviewers push on every link of it:

- **Identity:** SSO gives the user's id and groups. Cache the group expansion briefly (a minute or two); a fired employee's session must also die quickly.
- **Index:** each chunk carries its source document's ACL. When the ACL changes at the source, the index must follow. **Permission-change propagation delay is a security property**: set a target (say, under 5 minutes), measure it, and alert on it. Permission changes take a fast path that only updates metadata, separate from the slow re-embedding path.
- **Deletion:** a deleted document must leave the index, every cache, and any stored conversation excerpt per the retention policy.
- **Tools:** per-user OAuth tokens, short-lived, refreshed by the platform, stored encrypted ([SaaS OAuth tokens](info:saas-oauth-tokens), [secrets management](info:secrets-management)). If a token is revoked, the tool fails with a clear message instead of falling back to some broader identity.
- **Test it:** a revocation drill. Remove a user from a group, then check that within the target time they can no longer retrieve a document of that group.

Confidential areas (HR, legal, board material) get stricter handling: a separate index or a strict filter, and **never** a shared cache entry or a shared prompt prefix that mixes their content with anyone else's. Treat them the way a SaaS product treats tenants ([tenant isolation](info:tenant-isolation)).

### Prompt injection and the lethal trifecta

A run is dangerous when it combines three things: access to **private data**, exposure to **untrusted content** (a document, an email, a web page), and a way to **communicate externally** (send an email, create a public ticket, fetch a URL). Any document can carry instructions, so you remove one leg structurally instead of hoping the model ignores them ([prompt injection](https://balaji1202.github.io/aiengineering.info/prompt-injection.html)):

- Classify every tool: **read** (search, query), **external** (send email, create a ticket visible to others), **irreversible** (delete, pay).
- Give each agent profile only the tools its task needs. The "answer questions" profile has no outbound tools at all.
- After untrusted content has entered a run, any external or irreversible action requires approval, with the exact recipient and content shown.
- Write tools draft; people send. "Draft an email" creates a draft in the user's mailbox, and the user presses Send in their own client.
- Filter what leaves: no arbitrary URLs in rendered markdown (images can carry data out in their query string), and an allowlist for any fetch tool ([egress control](info:egress-control)).

### Durable runs and streaming

A run is a leased job: if its worker dies, another resumes from the last [checkpoint](https://balaji1202.github.io/aiengineering.info/checkpoints.html), and the step's idempotency key keeps a replay from creating a second ticket. Events go to `run_events` before the client, so the stream survives a disconnect, and a run waiting for approval can sit for hours without holding a thread. Cancellation is a status change the worker checks between steps: an in-flight model call is aborted, and a tool call with effects finishes and is recorded.

### Cost control

Budgets are checked **before** each model call, not totalled after: per run (tokens and steps), per user per day, and per team per month through the gateway. The levers, roughly in order of size:

1. **Prompt caching** of the stable prefix: system prompt and tool definitions first, nothing per-request ahead of them ([cost](https://balaji1202.github.io/aiengineering.info/cost.html)).
2. **Send less:** fewer, better passages after [reranking](https://balaji1202.github.io/aiengineering.info/retrieval-reranking.html); summarize old history instead of resending it.
3. **Route by difficulty:** a small model classifies the request and rewrites the query; the large model answers.
4. **Exact-match caching** of retrieval results. Caching *answers* is risky here: two users asking the same question may be allowed to see different documents, so any answer cache key must include the user's permission set, which makes hits rare. [Semantic caching](info:semantic-caching) adds the risk of serving a near-miss answer; don't count on it.

### Quality

Quality is measured like latency: with a target and a gate. A golden set of a few hundred labeled questions, retrieval recall@k, faithfulness and citation accuracy, "I don't know" when nothing relevant is retrieved, a judge calibrated against human labels, and a CI gate on all of it ([eval platform](info:eval-platform)). In production: thumbs, reformulated questions, escalations, and a sample of runs graded every day.

## Failure modes

| Failure | What happens | Response |
|---|---|---|
| Model provider outage or overload | Calls fail or time out | Gateway falls back to another model ([fallbacks](https://balaji1202.github.io/aiengineering.info/fallbacks.html)); if all fail, degrade to search results with citations |
| Provider rate limit at peak | 429s | Per-team quotas in the gateway; batch work moved off-peak |
| Retrieval finds nothing relevant | Model guesses | Score threshold; the answer says "I couldn't find this" and shows the closest documents |
| Worker crash mid-run | Run stalls | Lease expires; another worker resumes from the checkpoint; idempotent tool calls |
| Client disconnects | Stream lost | Reconnect with `Last-Event-ID`; the run never depended on the connection |
| Connector token revoked | Tool fails | Clear error to the user; no fallback to a broader identity |
| Permission revoked at source | Stale ACL in index | Fast ACL sync path with a propagation target and alert |
| Prompt injection in a document | Model tries an outbound action | Blocked by tool profile or approval; logged and alerted |
| Runaway loop | Cost spike | Step, token and time limits per run |
| Embedding model change | Old and new vectors incompatible | Build a second index, evaluate, switch, then delete the old one |

## Trade-offs

- **Quality, cost and latency.** A bigger model, more passages and reranking improve answers and cost money and seconds. Decide per profile, on the eval set.
- **Automation and approval.** Every approval adds friction; too few add risk. Start strict, then relax the rules that the approval data shows are always approved.
- **One general agent or several narrow ones.** Narrow profiles have smaller blast radius and are easier to evaluate; a general one is simpler for users. A router in front of narrow profiles is the usual compromise ([workflows vs. agents](https://balaji1202.github.io/aiengineering.info/workflows-vs-agents.html)).
- **Index freshness and ingestion cost.** Webhooks for fast-changing sources, periodic crawls for the rest; permission changes always on the fast path.
- **Strict permissions and recall.** Filtering before ranking can return fewer results for users with narrow access. That's the correct behavior.
- **Build or buy.** A vector database product, a managed gateway, an agent framework. Buy what isn't your differentiator, but keep the permission model and the audit log in your own hands.

## In the interview

A workable 45-minute pace: requirements and estimates in 5 to 8 minutes, the API and core decision in 5, the architecture in 10, deep dives for 15 to 20, and the last 5 for failure modes and trade-offs. Have three deep dives ready; expect to cover two.

### The first five minutes

Ask who uses it and how many (10,000 employees, about half daily), which sources (wiki, drives, tickets), which actions (read-only or with effects), and whether users have different permissions (they always do). Then say the estimate out loud: about 25 turns per second at peak, a few billion tokens a day, an index that fits on one node. Conclude: "throughput is easy; the design is about permissions, safety and cost."

### Three deep dives to expect

1. **Permissions:** how ACLs get into the index, how fast a revocation propagates, why per-user OAuth instead of a service account.
2. **Prompt injection:** the trifecta, tool classification, approval with the exact action, egress filtering.
3. **Reliability of runs:** what happens when the worker crashes after creating a ticket, and when the user closes the tab.

### Trade-offs to name

Quality versus cost versus latency; approval friction versus risk; one agent versus narrow profiles; freshness versus ingestion cost.

### Common mistakes

- Enforcing permissions with instructions in the prompt, or filtering *after* retrieval.
- One service account for all connectors.
- Treating a chat turn as a synchronous request with no job, checkpoint or resume.
- No cost estimate, or one without stated token assumptions.
- "We'll evaluate it" with no golden set, metric or gate.
- Claiming a semantic cache will cut cost a lot without saying how wrong hits are prevented.

## Summary

- The load is small; the drivers are access control, safety and cost.
- The core decision: the model is untrusted. Every retrieval and tool call runs as the user, through code that enforces permissions and capabilities.
- A run is a durable job with checkpoints, idempotent tool calls, and a resumable event stream.
- Remove a leg of the lethal trifecta structurally: narrow tool profiles, approvals with the exact action, drafts instead of sends, egress filtering.
- Permission-change propagation is a security property with a target and an alert.
- Budgets are checked before each call; prompt caching, sending less and routing by difficulty are the big levers.
- Quality has a golden set, a calibrated judge, a CI gate and production monitoring.
