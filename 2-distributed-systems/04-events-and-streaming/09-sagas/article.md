# Sagas

When a multi-step form fails on step 3, you don't leave the user with half of it saved: you either delete the draft or tell them exactly what remains. Inside one database, a transaction does that for you. When the steps live in **different services**, there's no shared transaction, so you have to build the undo yourself. A **saga** is the standard way, and this article shows, with a simulation, why the details decide whether it works.

## What a saga is

A saga is a sequence of **local transactions**, one per service, each with a **compensating action** that undoes its effect if a later step fails:

| Step | Compensation |
|---|---|
| 1. Reserve stock | Release stock |
| 2. Charge card | Refund card |
| 3. Create shipment | Cancel shipment |
| 4. Send confirmation | (none: the point of no return) |

If step 3 fails, run the compensations for steps 2 and 1, in reverse order. The orchestrator from [Choreography and orchestration](info:choreography-orchestration) is the usual driver.

A saga doesn't give you isolation: between steps, other parts of the system can see the in-between state (stock reserved before payment succeeded). What it gives you is **eventual atomicity**: in the end, either every step happened or every completed step was compensated.

A **compensation is not a rollback.** A rollback makes uncommitted changes vanish as if they never happened. A compensation is a **new** business action that semantically reverses a committed one: the customer's statement shows the charge *and* the refund. Some actions can't be reversed at all (an email that's been sent, a parcel that's left the warehouse), so put them **last**, after every step that can still fail.

## Why the details matter

Let's simulate it. Three services (inventory, payments, shipping) each count how many times their effect was applied per order. Every call can fail in two ways, as real calls over a network do ([Unreliable networks](info:unreliable-networks)):

- 8 percent of the time it **fails cleanly**: nothing happened.
- 8 percent of the time it **does the work and loses the reply**: the caller sees a timeout, but the effect happened.

The orchestrator tries each step up to three times and compensates if a step still fails. We run 3,000 orders through three versions:

```java
import java.util.*;

public class SagaSimulation {
    enum Variant { NOT_IDEMPOTENT, IDEMPOTENT, ROBUST }

    static class Failed extends Exception {}          // nothing happened
    static class Timeout extends Exception {}         // it may have happened: the reply was lost

    // One downstream service: counts how many times its effect is applied per order.
    static class Service {
        final Map<Integer, Integer> applied = new HashMap<>();
        final Set<String> seenKeys = new HashSet<>();
        final boolean idempotent;
        final Random random;

        Service(boolean idempotent, Random random) { this.idempotent = idempotent; this.random = random; }

        void call(int order, String key, int delta) throws Failed, Timeout {
            double r = random.nextDouble();
            if (r < 0.08) throw new Failed();
            if (!idempotent || seenKeys.add(key)) applied.merge(order, delta, Integer::sum);
            if (r < 0.16) throw new Timeout();         // the work is done, but the caller never hears
        }

        boolean happened(String key) { return seenKeys.contains(key); }   // the status query
        int count(int order) { return applied.getOrDefault(order, 0); }
    }

    record Step(Service service, String name) {}

    static void run(Variant variant, long seed) {
        var random = new Random(seed);
        boolean idem = variant != Variant.NOT_IDEMPOTENT;
        var inventory = new Service(idem, random);
        var payments = new Service(idem, random);
        var shipping = new Service(idem, random);
        var steps = List.of(new Step(inventory, "reserve"), new Step(payments, "charge"), new Step(shipping, "ship"));
        var failedSagas = new HashSet<Integer>();

        for (int order = 0; order < 3000; order++) {
            int done = 0;
            for (var step : steps) {
                if (!attempt(variant, step, order, "", +1)) break;
                done++;
            }
            if (done < steps.size()) {
                failedSagas.add(order);
                for (int i = done - 1; i >= 0; i--) {          // compensate in reverse order
                    compensate(variant, steps.get(i), order);
                }
            }
        }

        int doubleCharge = 0, wrongStock = 0, paidNotShipped = 0, shippedNotPaid = 0, heldByDead = 0;
        for (int o = 0; o < 3000; o++) {
            int held = inventory.count(o), paid = payments.count(o), shipped = shipping.count(o);
            if (paid > 1) doubleCharge++;
            if (held > 1 || held < 0) wrongStock++;
            if (paid >= 1 && shipped <= 0) paidNotShipped++;
            if (shipped >= 1 && paid <= 0) shippedNotPaid++;
            if (failedSagas.contains(o) && held >= 1 && shipped <= 0) heldByDead++;
        }
        System.out.printf("%-15s %6d %6d %6d %6d %6d%n", variant,
                doubleCharge, wrongStock, paidNotShipped, shippedNotPaid, heldByDead);
    }

    // Try a step up to three times. Returns true if the orchestrator believes it happened.
    static boolean attempt(Variant variant, Step step, int order, String prefix, int delta) {
        String key = order + ":" + prefix + step.name();       // idempotency key: saga id + step
        boolean unknown = false;
        for (int tries = 0; tries < 3; tries++) {
            try {
                step.service().call(order, key, delta);
                return true;
            } catch (Failed f) {
                // this attempt did nothing
            } catch (Timeout t) {
                unknown = true;                                // some attempt may have done the work
            }
        }
        if (unknown && variant == Variant.ROBUST) {
            return step.service().happened(key);               // ask, don't guess
        }
        return false;                                          // assume it failed
    }

    static void compensate(Variant variant, Step step, int order) {
        if (variant == Variant.ROBUST) {
            while (!attempt(variant, step, order, "undo-", -1)) { }   // retry until it succeeds
        } else {
            attempt(variant, step, order, "undo-", -1);              // three tries, then give up
        }
    }

    public static void main(String[] args) {
        System.out.println("variant         double  wrong   paid,  shipped stock");
        System.out.println("                charge  stock   not    not     held by");
        System.out.println("                                shipped paid   dead orders");
        for (var v : Variant.values()) run(v, Long.parseLong(args.length > 0 ? args[0] : "8"));
    }
}
```

```
variant         double  wrong   paid,  shipped stock
                charge  stock   not    not     held by
                                shipped paid   dead orders
NOT_IDEMPOTENT     254    272     12      9     16
IDEMPOTENT           0      0     11     10     15
ROBUST               0      0      0      0      0
```

Other seeds give different numbers with the same shape. This table is the lesson, one row at a time.

**Retries without idempotency.** A lost reply makes the orchestrator retry a step that already happened. 254 customers were charged more than once, and stock counts were wrong for 272 orders. Retries are necessary, and without idempotency they're dangerous.

**Idempotent steps.** Each call now carries a key, `order:step`, and the service ignores a key it has seen, the same idea as the idempotency keys in [Reliability patterns](info:reliability-patterns). Double charges and wrong stock vanish. But inconsistencies remain: customers who paid and got nothing, shipments for orders that were refunded, stock held by dead orders. Two causes:

- **Guessing about unknown outcomes.** After three timeouts, the orchestrator **assumed the step failed**. Often it had succeeded, so the orchestrator compensated the earlier steps and left this one in place: the customer was charged, and the stock released.
- **Abandoned compensations.** A refund that failed three times was given up on, leaving the customer charged for an order that no longer exists.

**The `ROBUST` version** fixes both. When the outcome is unknown, it **asks the service** what happened (a status query by idempotency key) instead of guessing. And it **retries compensations until they succeed**. Zero inconsistencies.

```smart header="What the simulation assumes"
It's a single-threaded simulation with no real network. The status query never fails, and "retry until it succeeds" retries instantly. Real systems retry with backoff, must survive the orchestrator itself crashing mid-saga (hence persisted state), and need a human when a compensation keeps failing for hours. The shape of the result holds; the numbers are only as real as the failure rates we chose.
```

## Rules for sagas that work

1. **Every step and every compensation is idempotent**, keyed by saga id and step name, so a retry is recognized as one.
2. **Unknown is not failure.** On a timeout, query the state before deciding. This is the outcome-unknown problem again; never resolve it by guessing.
3. **Compensations must eventually succeed.** Persist the intent, retry with backoff for as long as it takes, and alert a human past a threshold. A compensation that gives up leaves the system permanently inconsistent.
4. **Persist the saga's state** (current step, completed steps, pending compensations) durably, before and after each step, so a crashed orchestrator resumes instead of forgetting.
5. **Order the steps.** Cheap, reversible steps first; irreversible ones last. After the **pivot**, the point of no return, the saga only moves forward, retrying until done.
6. **Make in-between states explicit.** Stock that's reserved but not sold is a visible "pending" state other flows can see and respect, a **semantic lock**, not an accident.
7. **Timeouts everywhere**, and a sweeper that finds sagas stuck too long in one state.

## The state machine, with failures

The orchestrator's transition table from the previous article, extended with the failure paths:

| State | Reply | Next state | Send |
|---|---|---|---|
| RESERVING | StockReserved | CHARGING | ChargeCard |
| RESERVING | StockUnavailable | FAILED | (nothing to undo) |
| CHARGING | PaymentCaptured | SHIPPING | CreateShipment |
| CHARGING | PaymentDeclined | COMPENSATING | ReleaseStock |
| SHIPPING | ShipmentCreated | COMPLETED | SendConfirmation |
| SHIPPING | ShipmentFailed | COMPENSATING | RefundCard, ReleaseStock |
| any | timeout | (same state) | a status query, then decide |
| COMPENSATING | all compensations done | FAILED | (nothing) |

Every row is a test case.

## Alternatives

- **Two-phase commit** (2PC): a coordinator first asks every database to *prepare*, which means promising it can commit and holding its locks, and only when all have said yes tells them all to commit. It gives real atomicity across databases, but a participant that's prepared and loses its coordinator blocks, holding locks, until the coordinator returns. It's rarely available across services you don't control, such as a payment provider.
- **Avoid the need.** If two steps always change together, perhaps they belong in one service and one database, where a plain transaction does the job.
- **Reconciliation.** A periodic job compares the systems and repairs differences. Many businesses run on this, and even with sagas it's a good safety net.

## What goes wrong

- **Compensations that aren't retried**, or that can fail permanently.
- **Treating a timeout as a failure.**
- **Saga state that isn't persisted**, lost when the orchestrator restarts.
- **Irreversible steps early** in the flow.
- **No visibility of stuck sagas.**
- **Forgetting the missing isolation**: another flow reads the half-finished state and acts on it, such as a customer seeing "paid" with no shipment yet.

## Summary

- A saga is a sequence of local transactions with compensating actions, giving eventual atomicity without a distributed transaction, and no isolation.
- A compensation is a new business action, not a rollback; irreversible steps go last.
- In the simulation, retries without idempotency double-charged 254 of 3,000 customers; idempotent steps fixed that but left inconsistencies from guessing and from abandoned compensations.
- Querying status on unknown outcomes and retrying compensations until they succeed removed every inconsistency.
- Persist saga state, time out, sweep for stuck sagas, and make in-between states explicit.
