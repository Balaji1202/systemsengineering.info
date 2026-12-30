The changed parts of `OrderWorkflow`:

```java
enum State { RESERVING, CHECKING_FRAUD, CHARGING, SHIPPING, COMPENSATING, COMPLETED, FAILED }

sealed interface Reply permits StockReserved, StockUnavailable, FraudCleared, FraudSuspected,
        PaymentCaptured, PaymentDeclined, ShipmentCreated, ShipmentFailed {}
record FraudCleared() implements Reply {}
record FraudSuspected() implements Reply {}
// ... the other replies as before

static Step next(State state, Reply reply) {
    return switch (state) {
        case RESERVING -> switch (reply) {
            case StockReserved r -> new Step(State.CHECKING_FRAUD, List.of("CheckFraud"));
            case StockUnavailable r -> new Step(State.FAILED, List.of());
            default -> throw new IllegalStateException(reply + " in " + state);
        };
        case CHECKING_FRAUD -> switch (reply) {
            case FraudCleared r -> new Step(State.CHARGING, List.of("ChargeCard"));
            case FraudSuspected r -> new Step(State.COMPENSATING, List.of("ReleaseStock"));
            default -> throw new IllegalStateException(reply + " in " + state);
        };
        // CHARGING, SHIPPING and the final states as before
    };
}
```

With `main` feeding `StockReserved` then `FraudSuspected`:

```
RESERVING    + StockReserved     -> CHECKING_FRAUD send [CheckFraud]
CHECKING_FRAUD + FraudSuspected    -> COMPENSATING send [ReleaseStock]
```

One function changed, plus the new fraud service. The compiler helps: with sealed replies, a `switch` that forgets a case doesn't compile unless it has a `default`.

**Choreographed**, the change ripples. The fraud service subscribes to `StockReserved` and publishes `FraudCleared` or `FraudSuspected`. Payments must stop reacting to `StockReserved` and react to `FraudCleared` instead, a change to a service that has nothing to do with fraud, and its deploy must be coordinated with the fraud service's. Inventory must react to `FraudSuspected` by releasing stock. Three services change for one new step.

**Finding stuck orders.** With orchestration, query the orchestrator's state table: orders in `CHECKING_FRAUD` for longer than the fraud service's normal latency; better, the orchestrator's timeout fires and alerts. With choreography, there's no record that order 4821 is waiting for anything; someone has to correlate "has `StockReserved`" with "has no fraud event after 10 minutes" across topics, which is a monitoring job you have to build.
