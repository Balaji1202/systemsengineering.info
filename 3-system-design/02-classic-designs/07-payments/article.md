# Payments

Every checkout has an awkward moment: the user clicks "Pay", the spinner turns, the request times out, and nobody knows whether the card was charged. Should the page say "failed"? Should it let them click again?

On the backend that moment is the whole design. Payments aren't a throughput problem; they're a **correctness** problem under retries, crashes and remote systems that give ambiguous answers. Almost everything comes from earlier articles: the double-entry [ledger](info:ledger), idempotency keys from [Reliability patterns](info:reliability-patterns), the [outbox](info:outbox), [sagas](info:sagas), and reconciliation. This design puts them together.

## Requirements

**Functional:**

- Charge a customer for an order, through a payment provider (Stripe, Adyen and similar). We never talk to card networks directly.
- Refund, fully or partially.
- Pay out to sellers, minus a platform fee.
- Keep a ledger of every movement of money, and reconcile it with the provider's reports.

**Non-functional:**

- **No lost charges, no double charges, no money created or destroyed.** Correctness above everything else.
- **Auditability:** every cent explainable, years later.
- **Idempotent APIs:** clients and our own workers will retry.
- Payment initiation stays available, and degrades by queueing or clearly reporting "pending" rather than guessing.
- Card numbers never touch our systems: the provider tokenizes them in the browser, and we only see a token. That keeps us out of the strictest card-data compliance scope (confirm the details with your compliance team).

**Out of scope:** fraud scoring models, tax calculation, building a card processor.

## Estimates

Assume 10 million payments per day:

| Quantity | Estimate |
|---|---|
| Payments | 10M / 86,400 ≈ **115/s** average, ~1,000/s on a sale day |
| Ledger entries | ~5 per payment over its life (capture, fee, refund, payout) |
| Ledger storage | 10M × 5 × 200 B ≈ 10 GB/day, **~3.6 TB/year**, kept for years |

The conclusion: **1,000 writes per second is modest for one well-run Postgres primary.** We don't need to shard to start, and we shouldn't: keeping every payment and its ledger entries in one database lets us use ordinary ACID transactions, which is exactly what correctness needs. Storage grows steadily and must be kept for regulatory periods, so plan partitioning by month and archiving, not heroic scaling.

## API

```text
POST /v1/payments
     Idempotency-Key: 9b2f6c1e-...
     {"order_id": "A-10234", "amount_minor": 10000, "currency": "USD", "payment_method": "pm_tok_..."}
  -> 201 {"id": "pay_6f1c...", "status": "captured"}
  -> 202 {"id": "pay_6f1c...", "status": "pending_confirmation"}
  -> 402 {"id": "pay_6f1c...", "status": "failed", "reason": "card_declined"}

GET  /v1/payments/{id}
POST /v1/payments/{id}/refunds   Idempotency-Key: ...   {"amount_minor": 2500}
POST /webhooks/provider          (signed by the provider)
```

Three rules:

- **Money is an integer in minor units** (cents) plus a currency code. Never a `double`: `0.1 + 0.2` isn't `0.3`.
- **Every mutating call carries an idempotency key.** A retry with the same key returns the original result. A retry with the same key and a *different* body is a client bug: return `422`. That's why we store a hash of the request with the key.
- **`pending_confirmation` is a real answer.** The client shows "we're confirming your payment" and polls `GET`, instead of offering a second "Pay" button.

## The core decision: what to do when you don't know

A request to the provider can end three ways: success, a definite failure (card declined), or **no answer** (a timeout, a dropped connection, a `500`). In the third case the charge may or may not have happened. [Unreliable networks](info:unreliable-networks) explains why no timeout setting can remove that uncertainty.

The tempting answers are both wrong. `PaymentSim.java` simulates a provider that charges the card and then times out on 20% of calls:

```java
import java.util.*;
import java.util.concurrent.TimeoutException;

public class PaymentSim {
    // A fake payment provider. 20% of calls charge the card and then time out,
    // so the caller can't tell whether the charge happened.
    static class Provider {
        final Map<String, Long> chargesByReference = new HashMap<>();
        final Random rnd = new Random(3);
        int totalCharges = 0;

        void charge(String reference, long amountMinor) throws TimeoutException {
            if (!chargesByReference.containsKey(reference)) {     // provider-side idempotency
                chargesByReference.put(reference, amountMinor);
                totalCharges++;
            }
            if (rnd.nextInt(100) < 20) throw new TimeoutException("read timed out");
        }

        Optional<Long> lookup(String reference) {
            return Optional.ofNullable(chargesByReference.get(reference));
        }
    }

    enum Status { CREATED, CAPTURED, FAILED, PENDING_CONFIRMATION }

    public static void main(String[] args) {
        int payments = 1_000;

        // Strategy 1: on timeout, retry with a fresh reference.
        var p1 = new Provider();
        for (int i = 0; i < payments; i++) {
            for (int attempt = 0; ; attempt++) {
                try {
                    p1.charge("order-" + i + "-attempt-" + attempt, 4_999);
                    break;
                } catch (TimeoutException e) { /* try again */ }
            }
        }
        System.out.printf("retry with a new reference : %d charges for %d payments%n", p1.totalCharges, payments);

        // Strategy 2: on timeout, assume it failed and tell the customer.
        var p2 = new Provider();
        int markedFailedButCharged = 0;
        for (int i = 0; i < payments; i++) {
            String ref = "order-" + i;
            try {
                p2.charge(ref, 4_999);
            } catch (TimeoutException e) {
                if (p2.lookup(ref).isPresent()) markedFailedButCharged++;
            }
        }
        System.out.printf("assume failure on timeout  : %d customers charged for a 'failed' payment%n",
                markedFailedButCharged);

        // Strategy 3: one reference per payment, PENDING on timeout, a reconciler settles it.
        var p3 = new Provider();
        var status = new HashMap<String, Status>();
        for (int i = 0; i < payments; i++) {
            String ref = "pay-" + i;                       // our payment id, sent as the provider reference
            status.put(ref, Status.CREATED);
            try {
                p3.charge(ref, 4_999);
                status.put(ref, Status.CAPTURED);
            } catch (TimeoutException e) {
                status.put(ref, Status.PENDING_CONFIRMATION);
            }
        }
        long pending = status.values().stream().filter(s -> s == Status.PENDING_CONFIRMATION).count();
        for (var e : status.entrySet()) {                  // the reconciler, run later
            if (e.getValue() == Status.PENDING_CONFIRMATION) {
                e.setValue(p3.lookup(e.getKey()).isPresent() ? Status.CAPTURED : Status.FAILED);
            }
        }
        long captured = status.values().stream().filter(s -> s == Status.CAPTURED).count();
        System.out.printf("pending + reconciler       : %d charges, %d captured, %d were pending%n",
                p3.totalCharges, captured, pending);
    }
}
```

```
retry with a new reference : 1251 charges for 1000 payments
assume failure on timeout  : 196 customers charged for a 'failed' payment
pending + reconciler       : 1000 charges, 1000 captured, 196 were pending
```

- **Retrying blindly** charged 1,000 customers 1,251 times. Each retry looked like a new payment to the provider.
- **Assuming failure** told 196 customers their payment failed while their card was charged. They'll pay again, or call their bank.
- **Treating "no answer" as unknown** gives exactly one charge per payment. Two things make it work: we send our own payment ID as the provider's idempotency reference, so retries can't create a second charge, and a timeout moves the payment to `pending_confirmation` until someone *asks the provider* what happened.

That's the core decision: **the outcome of a remote call is a state, and "unknown" is one of the states.** In practice the answer arrives through two channels, whichever comes first: the provider's **webhook**, and a **reconciler** that looks up pending payments by reference after a minute or so.

```warn header="Never retry a charge with a new reference"
The provider's idempotency only works if the retry uses the same reference. Generate the payment ID once, when the payment row is created, and reuse it for every attempt, every worker, and every restart.
```

## Data model

Payments, a double-entry ledger, the idempotency key and an outbox, all in one Postgres database:

```sql
CREATE TABLE payments (
    id               uuid PRIMARY KEY,
    idempotency_key  text NOT NULL,
    merchant_id      bigint NOT NULL,
    order_id         text NOT NULL,
    amount_minor     bigint NOT NULL CHECK (amount_minor > 0),
    currency         char(3) NOT NULL,
    status           text NOT NULL CHECK (status IN
                       ('created', 'pending_confirmation', 'captured', 'failed', 'refunded')),
    refunded_minor   bigint NOT NULL DEFAULT 0 CHECK (refunded_minor BETWEEN 0 AND amount_minor),
    request_hash     text NOT NULL,
    provider_ref     text,
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (merchant_id, idempotency_key)
);

CREATE TABLE ledger_transactions (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    payment_id  uuid REFERENCES payments(id),
    kind        text NOT NULL,              -- 'capture', 'refund', 'payout', 'fee', ...
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ledger_entries (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    transaction_id  bigint NOT NULL REFERENCES ledger_transactions(id),
    account         text NOT NULL,          -- 'provider_receivable', 'merchant_42_payable', ...
    amount_minor    bigint NOT NULL,        -- positive = debit, negative = credit
    currency        char(3) NOT NULL
);
```

**The ledger is the truth, and it's append-only.** Each ledger transaction's entries sum to zero. A balance is a sum of entries, not a column someone updates. A mistake is fixed with a new, compensating transaction, never by editing an old entry. [Building a ledger](info:ledger) showed why: concurrent updates to balance columns produced wrong totals, while the transactional ledger came out exact. If reads of a balance get expensive, keep a materialized balance row updated in the *same* transaction as its entries.

**The status is a state machine**, enforced by conditional updates. The capture, its ledger entries and an outbox event commit together:

```sql
BEGIN;
UPDATE payments SET status = 'captured', provider_ref = 'ch_123', updated_at = now()
WHERE id = '6f1c1c3e-5a37-4c47-9a39-0b6e3f6d2a11' AND status IN ('created', 'pending_confirmation');
-- the application continues only if exactly one row was updated

WITH t AS (
    INSERT INTO ledger_transactions (payment_id, kind)
    VALUES ('6f1c1c3e-5a37-4c47-9a39-0b6e3f6d2a11', 'capture') RETURNING id
)
INSERT INTO ledger_entries (transaction_id, account, amount_minor, currency)
SELECT t.id, e.account, e.amount, 'USD' FROM t, (VALUES
    ('provider_receivable',  10000),
    ('merchant_42_payable',  -9700),
    ('platform_fee_revenue',  -300)) AS e(account, amount);

INSERT INTO outbox (topic, payload)
VALUES ('payment.captured', '{"payment_id": "6f1c1c3e-5a37-4c47-9a39-0b6e3f6d2a11"}');
COMMIT;
```

```
UPDATE 1
INSERT 0 3
INSERT 0 1
```

A webhook and the reconciler may both try to capture the same payment. The second one's `UPDATE` matches no row (`UPDATE 0`), so it stops before writing ledger entries: the money is recorded once. The invariant is easy to check, and worth running continuously:

```sql
SELECT currency, sum(amount_minor) AS must_be_zero FROM ledger_entries GROUP BY currency;
```

```
 currency | must_be_zero
----------+--------------
 USD      |            0
```

Refunds use the same trick. `refunded_minor + 2500 <= amount_minor` in the `WHERE` clause, plus the `CHECK` constraint, make it impossible to refund more than was captured, even with two refund requests racing.

## Architecture

![Payments architecture](payments-architecture.svg)

The payment flow:

1. Checkout sends `POST /v1/payments` with an idempotency key.
2. The payment API inserts the payment as `created` with `ON CONFLICT (merchant_id, idempotency_key) DO NOTHING`. If the row already existed, it returns that payment's current state: this is a retry.
3. It calls the provider with **the payment ID as the provider's idempotency reference**, with a timeout of a few seconds.
4. On success, one transaction: status `captured`, ledger entries, outbox event. On a definite decline: status `failed`, no ledger entries. On no answer: status `pending_confirmation`, return `202`.
5. The **webhook handler** verifies the provider's signature, then applies the final state with the same conditional update. Duplicate and out-of-order webhooks are harmless.
6. The **reconciler** picks up payments stuck in `pending_confirmation` for more than a minute, looks them up at the provider by reference, and settles them. It claims work with `FOR UPDATE SKIP LOCKED`, like the [job worker](info:job-worker).
7. An outbox relay publishes `payment.captured`, and the order service ships the order. Order and payment are separate services, so a failure after payment (out of stock) is undone with a refund, a compensating step in a [saga](info:sagas), not a distributed transaction.

**Daily reconciliation** is a separate job, and it's not optional. The provider sends a settlement report of every charge, refund and fee. The job compares it line by line with the ledger and opens an investigation for every difference: a charge we never recorded, a fee that doesn't match the contract, a refund the provider never executed. Reconciliation is how you find bugs in everything else.

## Deep dives

**Concurrency on balances.** If a seller's available balance is checked before a payout, two payouts must not both pass the check. Either lock the balance row (`SELECT ... FOR UPDATE`, in a consistent order to avoid deadlocks, see [Locks and deadlocks](info:locks-deadlocks)), or use a conditional update (`UPDATE balances SET available = available - $1 WHERE account = $2 AND available >= $1`).

**Payouts.** Batched, scheduled, idempotent per seller and period, with a hold period for risk (refunds and chargebacks arrive after the sale). A rejected bank transfer becomes a ledger reversal and a retry, not a deleted row.

**Multiple currencies.** Every entry has a currency and each transaction balances *per currency*. A currency conversion is its own ledger transaction across two currency accounts, recording the rate used.

**Webhooks.** Verify the signature, store the raw event with its provider event ID under a unique constraint, return `2xx` quickly, and process asynchronously. Expect duplicates, delays and reordering ([Delivery semantics](info:delivery-semantics)): a `charge.refunded` can arrive before `charge.succeeded`. Apply events through the state machine, which rejects transitions that don't make sense yet, and fetch the current state from the provider when in doubt.

**Fraud and abuse.** A risk check before authorization (velocity limits per card and account, rules, a model), 3-D Secure challenges where required, and rate limits on payment attempts ([Rate limiting](info:rate-limiting)). Card-testing attacks try thousands of stolen cards with small amounts.

**Sensitive data.** Never log full provider payloads or anything card-like. Provider API keys and webhook secrets live in a secrets manager ([Secrets management](info:secrets-management)) and rotate. Access to the ledger is narrow and audited.

**Scaling out, later.** When one primary isn't enough, partition by merchant (or account) so that each ledger transaction stays inside one partition ([Partitioning](info:partitioning)). Flows that cross partitions become sagas with compensations.

## Failure modes

| Failure | Effect | Mitigation |
|---|---|---|
| Provider times out | Unknown outcome | `pending_confirmation`; webhook or reconciler settles by reference |
| Crash after the provider charged, before we recorded | Charge not in our database | Payment row is `created`; the reconciler finds the charge by reference and records it |
| Client retries after a timeout | Possible double payment | Idempotency key returns the original payment |
| Duplicate or reordered webhooks | Double capture, wrong state | Unique provider event ID, conditional state transitions |
| Provider outage | Payments can't complete | Circuit breaker, clear "try later" to the user; queue only if the business accepts delayed charges; a second provider is a big project, not a switch |
| Ledger imbalance | Money "created" or "lost" | Continuous invariant query, page someone immediately |
| Clock skew between services | Wrong ordering of events | Order by database time and sequence numbers, not service clocks ([Clocks](info:clocks)) |

## Trade-offs

- **Correctness vs. availability:** a payment that can't be confirmed stays pending; we never guess.
- **Synchronous capture vs. asynchronous confirmation:** a fast answer for most users vs. honest "pending" for some.
- **One database vs. sharding:** simple ACID transactions vs. scale you don't need yet.
- **One provider vs. several:** simplicity vs. resilience; a second provider doubles reconciliation, webhooks and edge cases.
- **Balance columns vs. derived balances:** fast reads vs. a single source of truth (keep both, updated in one transaction).

## In the interview

**The first five minutes.** Clarify: which flows (charge, refund, payout), which provider, multi-currency? Estimate: around 100 payments per second, 1,000 at peak. Say the conclusion: "this isn't a scale problem; one Postgres primary handles it. The hard parts are idempotency, unknown outcomes from the provider, and an auditable ledger, so I'll spend the time there."

**A 45-minute plan.** In minutes: requirements and why the numbers are small (0 to 5); the API with idempotency keys (5 to 10); the payment state machine and unknown outcomes, the core decision (10 to 20); the ledger data model and the architecture (20 to 27); deep dives on timeouts, webhooks and reconciliation (27 to 38); failure modes and trade-offs (38 to 43); questions (43 to 45).

**Three deep dives to expect:**

1. The provider times out. What do you show the user, and how do you find out what happened? (Pending state, provider idempotency reference, webhook, reconciler.)
2. How do you make sure a retry never charges twice? (Idempotency key with a unique constraint and request hash; the same reference to the provider.)
3. How do you model money? (Integers in minor units, double-entry ledger, immutable entries, compensating transactions, reconciliation.)

**Trade-offs to name:** correctness over availability, one database over sharding, synchronous vs. asynchronous confirmation.

**Common mistakes:**

- Storing money as floating point.
- A `balance` column updated in place as the only record.
- Treating a timeout as a failure, or retrying with a new request ID.
- Proposing a distributed transaction across the order and payment services.
- Spending the interview on sharding for 115 writes per second.

## Summary

- Payments are a correctness problem; the load fits one database, so keep payments and ledger together and use ordinary transactions.
- A remote call has three outcomes; "unknown" is a state (`pending_confirmation`), settled by webhook or by looking up the provider by your reference.
- Idempotency at both ends: the client's key on your API, your payment ID as the provider's reference.
- An append-only, double-entry ledger in integer minor units is the source of truth; corrections are new entries.
- Conditional state transitions make webhooks, reconcilers and retries safe to repeat.
- Reconcile with the provider's settlement reports every day; it's how you find every other bug.
