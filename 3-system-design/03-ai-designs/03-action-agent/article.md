# Design: an agent that takes real actions

The [support bot](info:rag-support-bot) only talks. This design is about an agent that **does things**: issues refunds, creates return labels, rebooks deliveries. Talking wrongly costs trust; acting wrongly costs money, and some actions can't be undone.

The prompt:

> Design an AI agent for an online store's support team that resolves tickets by taking actions (refunds, return labels, delivery rebooking) safely.

aiengineering.info teaches the agent-side techniques: [approvals](https://balaji1202.github.io/aiengineering.info/approvals.html), [idempotency](https://balaji1202.github.io/aiengineering.info/idempotency.html), [checkpoints](https://balaji1202.github.io/aiengineering.info/checkpoints.html), [compensation](https://balaji1202.github.io/aiengineering.info/compensation.html). This article is about the system that makes them hold: where an action lives, who executes it, and how you prove afterward what happened. If you've ever disabled a submit button to stop a double order, you've met the problem. Here the "user" clicking twice is a retrying worker, a replayed agent step, or a manager double-clicking Approve, and the button is a payment API.

## Requirements

**Functional:**

- The agent reads the ticket, investigates with read-only tools (order, payments, delivery status, policy, customer history), and decides what to do.
- It can **propose** actions: refund (full or partial), return label, delivery rebooking.
- Actions within policy run automatically (say, a refund up to $50 inside the return window). Others wait for a human approver.
- The customer is notified when an action completes.
- Support leads can see every action, its reason, who approved it, and its outcome, and can reverse what's reversible.

**Non-functional:**

- **Effects happen at most once** per intended action: never two refunds for one decision, whatever crashes or retries.
- **Policy is enforced in code**, not by the model's judgment.
- **Every action is auditable:** which run proposed it, on whose behalf, which policy rule applied, who approved it, what the provider returned.
- **Bounded damage:** a prompt injection, a bug or a bad model version can't move unlimited money.
- **Approvals are fast enough** that customers aren't left waiting for days.
- Throughput is modest; correctness wins over latency everywhere.

## Estimates

Assumptions: 25,000 tickets per day; the agent handles 60%; 30% of its runs end in an action; a quarter of actions need approval; the average refund is $40; an agent run makes about 8 model calls of 8,000 input tokens each.

- **Runs:** 15,000 per day. **Actions:** 4,500 per day, about **0.05 per second**. Throughput is not a problem at any layer.
- **Approvals:** about 1,100 per day. At one minute each, that's 18 hours of human time a day: **two to three people doing nothing else**. The approval threshold is a staffing decision as much as a safety one.
- **Money:** refunds through the agent total about 4,500 × $40 ≈ **$180,000 per day**. A bug that doubles every refund costs that much per day. This number justifies every safeguard below.
- **Tokens:** 15,000 × 8 × 8,000 ≈ **1 billion input tokens per day**. At mid-tier list prices from December 2026 (prices change), that's a couple of thousand dollars a day, small next to the refunds it controls.

So: low volume, high stakes. Design for correctness, auditability and human workflow, not scale.

## API

The model sees tools; the rest of the system sees an action service.

```text
Tools the model can call (all go to the action service):
  propose_refund(order_id, amount_cents, reason)         -> {action_id, status}
  propose_return_label(order_id, items[])                -> {action_id, status}
  propose_rebooking(order_id, slot_id)                   -> {action_id, status}

Action service:
  GET  /actions?status=pending_approval                  -> the approval queue
  POST /actions/{id}/decision {approve | reject, reason} -> 200 | 409 if already decided
  POST /actions/{id}/reverse {reason}                    -> 202 (compensating action)
  GET  /actions/{id}                                     -> state, history, provider reference
```

Notice the verbs: the model **proposes**. There's no `issue_refund` tool. A proposal returns a status the agent can act on: `succeeded` (auto-approved and done), `pending_approval` (tell the customer a person will review it), or `rejected` with the policy reason.

## The core decision

**Separate deciding from doing.**

The model decides; a durable record captures the decision; a separate, boring executor does it. Concretely:

1. The agent's tool call creates a row in an `actions` table: a state machine, not a function call.
2. The **action service** checks policy in code and moves the row to `approved` or `pending_approval`.
3. An **executor** (a [job worker with a lease](info:workers-leases)) claims approved actions and calls the provider, passing the **action id as the idempotency key**.
4. The outcome (provider reference or error) is recorded on the row, with an audit event for every transition.

This gives you properties the agent loop alone can't:

- A crashed agent run, replayed from a checkpoint, proposes again; the database refuses the duplicate.
- A crashed executor leaves an action in `executing` with an expired lease; another executor retries with the same idempotency key, and the provider recognizes it.
- Approvals take hours without any process waiting.
- The audit trail is the table itself, not something reconstructed from logs.

It's the [transactional outbox](info:outbox) idea applied to an agent: write the intent durably first, perform the effect afterward, idempotently.

## Data model

```sql
CREATE TABLE actions (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id        uuid NOT NULL,                -- the agent run that proposed it
    kind          text NOT NULL,                -- refund, return_label, rebook_delivery
    target        text NOT NULL,                -- the order it acts on
    amount_cents  int,
    params        jsonb NOT NULL,
    on_behalf_of  text NOT NULL,                -- the customer
    status        text NOT NULL CHECK (status IN ('pending_approval', 'approved', 'rejected',
                      'expired', 'executing', 'succeeded', 'failed', 'compensated')),
    policy_reason text NOT NULL,                -- why it was auto-approved or needs a human
    decided_by    text,                         -- 'policy' or a person
    lease_until   timestamptz,
    provider_ref  text,                         -- the refund id the provider returned
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- At most one live refund per order, whatever the agent proposes.
CREATE UNIQUE INDEX one_refund_per_order ON actions (target)
    WHERE kind = 'refund' AND status NOT IN ('rejected', 'expired', 'failed');

CREATE TABLE action_events (                    -- append-only audit trail
    action_id   uuid NOT NULL REFERENCES actions,
    seq         bigint GENERATED ALWAYS AS IDENTITY,
    at          timestamptz NOT NULL DEFAULT now(),
    actor       text NOT NULL,
    from_status text,
    to_status   text NOT NULL,
    detail      jsonb
);
```

The partial unique index is the cheapest safeguard in the design. If the agent proposes a second refund for order `A-10456` while the first is live:

```
ERROR:  duplicate key value violates unique constraint "one_refund_per_order"
DETAIL:  Key (target)=(A-10456) already exists.
```

The action service turns that into a tool result ("a refund for this order already exists: action 6f1c…, status pending_approval") so the agent can tell the customer. If your policy allows several partial refunds per order, replace the index with a check that the total refunded never exceeds the amount paid, done in the same transaction as the insert.

State changes are **conditional updates**, so a double-click on Approve does nothing the second time:

```sql
UPDATE actions SET status = 'approved', decided_by = 'lead:priya'
WHERE id = '6f1c8a2e-0000-4000-8000-000000000001' AND status = 'pending_approval';
```

```
UPDATE 1      -- the first click
UPDATE 0      -- the second click: already decided, the API returns 409
```

Executors claim work with `FOR UPDATE SKIP LOCKED`, as in the [job worker](info:job-worker), taking approved actions and those whose lease has expired:

```sql
UPDATE actions SET status = 'executing', lease_until = now() + interval '2 minutes'
WHERE id = (
    SELECT id FROM actions
    WHERE status = 'approved' OR (status = 'executing' AND lease_until < now())
    ORDER BY created_at
    FOR UPDATE SKIP LOCKED
    LIMIT 1)
RETURNING id, kind, target, amount_cents;
```

The application role gets `INSERT` and `SELECT` on `action_events` and nothing else, so the audit trail can't be edited by the service that writes it.

## Architecture

![Action agent architecture](action-agent-architecture.svg)

1. A ticket starts an **agent run**. It investigates with read tools and the model, through the [LLM gateway](info:llm-gateway).
2. When it decides to act, it calls a `propose_*` tool. The **action service** validates the parameters against the records (does the order exist, does it belong to this customer, was it paid, how much), evaluates policy, and inserts the action with its status and reason.
3. Actions that need a human appear in the **approval UI**.
4. **Executors** claim approved actions and call the **payment provider**, **carrier** or **booking** API with the action id as idempotency key.
5. Each transition writes an event to the **audit log** and, on success, an outbox row that becomes a **customer notification**.
6. A **reconciler** compares actions with the provider's records.

## Deep dives

### Exactly-once effects

"Exactly once" over a network isn't something you get; you build "at least once, made idempotent" ([delivery semantics](info:delivery-semantics)). The dangerous moment is between the provider performing the refund and your database recording that it did. If the executor crashes there, the action stays `executing`, the lease expires, and another executor calls the provider again.

The fix is that the second call isn't a new request. It carries the same idempotency key, and the provider returns the original result ([Reliability patterns](info:reliability-patterns) covers the key itself). A small simulation with a fake provider that remembers keys, as real payment APIs do:

```java
var request = HttpRequest.newBuilder(provider.resolve("/refunds"))
        .timeout(Duration.ofSeconds(10))
        .header("Idempotency-Key", action.id().toString())   // the action id, never a new UUID
        .POST(HttpRequest.BodyPublishers.ofString(
                "{\"order\":\"%s\",\"amount\":%d}".formatted(action.orderId(), action.amountCents())))
        .build();
```

```
attempt 1: {"refund":"re_886a68ce"}  (crash before saving)
attempt 2: {"refund":"re_886a68ce"}  (saved as provider_ref)
refunds actually issued: 1
```

(The refund id is random and differs per run; the point is that both attempts get the same one.)

Three things make this hold in practice:

- **The key is the action id, created before any call.** Generating a fresh key per attempt defeats the purpose.
- **Know your provider's key window.** Providers keep idempotency keys for a limited time (often a day or so; check yours). An action retried after that window could execute twice, so executors give up and mark the action `failed` for human review well before it.
- **Reconcile.** For providers without idempotency keys, or when in doubt, look up by your own reference ("is there a refund for order A-10456 with our reference 6f1c…?") before retrying. A nightly reconciler compares every action with the provider's records and flags mismatches in both directions.

### Policy and limits

Policy is code that runs on the action service, using facts from your records, not from the model:

- **Per action:** amount limits, return window, item eligibility, payment method.
- **Per customer:** at most one refund per order; a velocity limit per customer per month.
- **Global:** a circuit breaker on the total auto-approved refund amount per hour. If the agent suddenly refunds five times its normal hourly total (a prompt injection campaign, a bad model version, a bug in a tool), new auto-approvals stop and everything goes to humans. Bounded damage is a number you choose.

Policy checks run twice: when the action is proposed, and again when the executor is about to run it. Between the two, the order may have been refunded by a human, cancelled, or charged back. Re-checking at execution time closes that gap.

### Approvals that work

The approval UI shows **the exact action from the actions row** ("Refund $249.00 to the original card for order A-10456"), the facts that matter (order, delivery date, earlier refunds), the policy rule that sent it to a human, the customer's message as quoted text, and the agent's reasoning, labeled as the agent's ([approvals](https://balaji1202.github.io/aiengineering.info/approvals.html)).

- **What's approved is what runs.** The executor runs the row, not a new proposal. If anything material changes (the amount, the order's state), the approval is invalidated and the action goes back to the queue.
- **Expiry:** an approval pending beyond, say, 24 hours expires and escalates; the customer hears something.
- **Separation of duties:** the person who triggered the agent can't approve its proposal.
- **Measure:** approval rate and time to decision per rule. A rule approved 99.9% of the time is friction, not safety; raise its threshold. A rule rejected often means the agent's proposals need work.

### Multi-step actions and compensation

"Return and refund" is two actions: a return label, then a refund when the carrier scans the parcel. That's a [saga](info:sagas): each step is an action row, and a failed later step triggers a compensating action for the earlier ones (void the label). Not everything can be compensated: an email can't be unsent and a refund can't be pulled back from the customer's bank by you. Classify actions as reversible or not, and require approval for irreversible ones at lower thresholds ([compensation](https://balaji1202.github.io/aiengineering.info/compensation.html)).

### Audit

The audit trail answers four questions for every action: who asked (the run and the customer it acted for), why (the policy rule, the agent's stated reason), who allowed it (policy or a named person), and what happened (provider reference, error). Store the model version and prompt version of the run too, so that "which refunds did the March prompt approve?" is a query. Keep the trail in an append-only table, export it to a store the service can't modify, and retain it per your financial-record policy ([threat modeling](info:threat-modeling) covers why repudiation matters).

## Failure modes

| Failure | What happens | Response |
|---|---|---|
| Agent proposes the same action twice | Duplicate refund | Partial unique index; the second proposal returns the first action |
| Executor crashes after the provider call | Retry could double-pay | Same idempotency key; reconcile by reference |
| Provider times out | Unknown outcome | Treat as unknown, not failed; retry with the same key or look up by reference |
| Order state changes before execution | Refund on a cancelled order | Re-check policy at execution; invalidate stale approvals |
| Approver double-clicks | Two decisions | Conditional update; 409 on the second |
| Approval queue backs up | Customers wait | Expiry and escalation; adjust thresholds with approval data |
| Prompt injection in a customer message | Agent proposes an outsized refund | Policy limits in code, approval above thresholds, hourly circuit breaker |
| Bad model or prompt release | Many wrong actions | Circuit breaker; actions tagged with versions so they can be found and reviewed |
| Partial saga | Label sent, refund failed | Compensating action or human task |
| Audit store tampering | No trustworthy record | Append-only permissions; export to a separate store |

## Trade-offs

- **Auto-approve threshold.** Lower means safer and more human work; the estimate showed approvals cost people. Set it per action kind and revisit with data.
- **Synchronous or asynchronous execution.** Running an auto-approved action inside the agent's tool call gives an immediate answer to the customer; queueing it survives crashes and retries better. A common middle: enqueue, then wait a few seconds for completion before returning `pending`.
- **Strict uniqueness or flexible policy.** One refund per order is simple and safe; partial refunds need a sum check and more tests.
- **Agent autonomy.** A workflow that only proposes from a fixed set of actions is easier to secure than an agent with general tools. Give the agent read tools freely and write tools narrowly ([least privilege](https://balaji1202.github.io/aiengineering.info/least-privilege.html)).

## In the interview

Use the same 45-minute pace as in the [assistant platform](info:ai-assistant-platform#in-the-interview): about 8 minutes of requirements and numbers, 15 for the API, core decision and architecture, 15 to 20 for deep dives, and 5 for failure modes and trade-offs.

### The first five minutes

Ask which actions, how much money, what's reversible, who approves today, and what the volume is. Estimate actions per day, approvals per day (and the human hours they cost), and money moved per day. Conclude: "low volume, high stakes: the design is about effects happening once, policy in code, and audit."

### Three deep dives to expect

1. **Crash between the provider call and the database write:** idempotency keys, leases, reconciliation.
2. **Approvals:** what the approver sees, double-clicks, stale approvals, expiry.
3. **Bounding damage:** policy limits, the circuit breaker, prompt injection.

### Trade-offs to name

Approval threshold versus human workload; synchronous versus queued execution; agent autonomy versus a fixed action set.

### Common mistakes

- An `issue_refund` tool that calls the payment API directly from the agent loop.
- Policy in the prompt ("never refund more than $50").
- A new idempotency key per retry.
- Treating a timeout as a failure and retrying without a key.
- Approving the model's description of an action instead of the stored action.
- No global limit, so one bad hour has no ceiling.

## Summary

- Low volume, high stakes: design for effects that happen once, policy in code, and a complete audit trail.
- Core decision: the model proposes; an action row records the intent; a separate executor performs it with the action id as idempotency key.
- A partial unique index and conditional state updates stop duplicate proposals and double approvals.
- The crash between provider call and database write is handled with the same idempotency key, provider key windows, and reconciliation.
- Re-check policy at execution time; invalidate approvals when facts change; add a global circuit breaker to bound damage.
- Multi-step actions are sagas with compensations; irreversible actions get stricter approval.
