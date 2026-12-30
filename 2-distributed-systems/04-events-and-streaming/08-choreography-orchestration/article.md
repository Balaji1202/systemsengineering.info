# Choreography and orchestration

Checkout needs several services in turn: reserve stock, take payment, arrange shipping. You can let each service listen for the previous step's event and do its own part, loosely coupled but hard to follow, or write one coordinator that drives the sequence explicitly, easy to read but knowing everything. This article compares the two styles for a process that spans several services, and shows what a coordinator has to get right.

## Two ways to run a multi-service process

Take an order: reserve stock, charge the card, create a shipment, send a confirmation. Four services are involved.

**Choreography.** There's no coordinator. Each service reacts to events and publishes its own: inventory hears `OrderPlaced` and publishes `StockReserved`, payments hears that and publishes `PaymentCaptured`, shipping hears that and publishes `ShipmentCreated`, notifications hears that and sends the email. Each service knows only the events it consumes and produces. Adding a fraud check means subscribing a new service to an event; nothing else changes.

**Orchestration.** A central **orchestrator** holds the process definition. It sends a command to each service in turn (`ReserveStock`, then `ChargeCard`, then `CreateShipment`), waits for the reply, and decides what's next, including what to undo when something fails. The flow is written in one place, and the orchestrator stores where each order is.

![Choreography and orchestration side by side](choreography-orchestration-styles.svg)

## Trade-offs

| | Choreography | Orchestration |
|---|---|---|
| Coupling | Low: services know events, not each other | The orchestrator knows every participant |
| Visibility | Poor: the process is spread across services | Good: one definition, one place to look up state |
| Changing the flow | Edit several services; cycles creep in | Edit the orchestrator |
| Failure handling | Each service on its own; coordinated undo is hard | Central and explicit |
| Single point of failure | None | The orchestrator, which must be highly available |
| Good for | Fan-out: independent reactions to a fact | Workflows: ordered steps with failure rules |

A useful rule: **choreography for fan-out, orchestration for workflows.** "When an order is placed, update analytics, refresh the search index and add loyalty points" is a set of independent reactions; nobody waits for anybody. "Reserve stock, then charge, then ship, and undo in reverse order if a step fails" has dependencies and rollback; it wants one owner.

## How choreography fails

- **The invisible process.** "What's the state of order 4821?" has no answer without querying five services.
- **Cycles.** A's event triggers B, whose event triggers C, whose event triggers A again.
- **Nobody notices a missing event.** If `ShipmentCreated` never comes, no service is waiting for it, so nothing times out. Someone has to watch for the **absence** of an event, which is a coordinator by another name.
- **Event sprawl.** Dozens of event types with unclear owners.
- **Debugging needs trace ids** carried through every event (the `trace_id` in [Event schemas](info:event-schemas)), or a request's path is lost at the first hop.

## How orchestration fails

- **A smart orchestrator with dumb services.** Business rules that belong in payments or shipping migrate into the coordinator, which becomes a monolith in the middle.
- **A bottleneck or single point of failure**, if it isn't run like any other critical service.
- **Coupling to every participant's API.**
- **A home-made workflow engine.** Once you need durable timers, retries, versioning and visibility, you're rebuilding a product that already exists; [Workflow engines](info:workflow-engines) looks at those products.

## The orchestrator is a state machine

Whatever runs it, the heart of an orchestrator is a state machine: in this state, given this reply, move to that state and send these commands. Java's sealed interfaces and pattern matching make it a pure function you can test without any infrastructure:

```java
import java.util.List;

public class OrderWorkflow {
    enum State { RESERVING, CHARGING, SHIPPING, COMPENSATING, COMPLETED, FAILED }

    sealed interface Reply permits StockReserved, StockUnavailable, PaymentCaptured, PaymentDeclined,
            ShipmentCreated, ShipmentFailed {}
    record StockReserved() implements Reply {}
    record StockUnavailable() implements Reply {}
    record PaymentCaptured() implements Reply {}
    record PaymentDeclined() implements Reply {}
    record ShipmentCreated() implements Reply {}
    record ShipmentFailed() implements Reply {}

    // What to do next: the new state, and the commands to send.
    record Step(State state, List<String> commands) {}

    static Step next(State state, Reply reply) {
        return switch (state) {
            case RESERVING -> switch (reply) {
                case StockReserved r -> new Step(State.CHARGING, List.of("ChargeCard"));
                case StockUnavailable r -> new Step(State.FAILED, List.of());
                default -> throw new IllegalStateException(reply + " in " + state);
            };
            case CHARGING -> switch (reply) {
                case PaymentCaptured r -> new Step(State.SHIPPING, List.of("CreateShipment"));
                case PaymentDeclined r -> new Step(State.COMPENSATING, List.of("ReleaseStock"));
                default -> throw new IllegalStateException(reply + " in " + state);
            };
            case SHIPPING -> switch (reply) {
                case ShipmentCreated r -> new Step(State.COMPLETED, List.of("SendConfirmation"));
                case ShipmentFailed r -> new Step(State.COMPENSATING, List.of("RefundCard", "ReleaseStock"));
                default -> throw new IllegalStateException(reply + " in " + state);
            };
            case COMPENSATING, COMPLETED, FAILED -> throw new IllegalStateException(reply + " in " + state);
        };
    }

    public static void main(String[] args) {
        State s = State.RESERVING;          // started by sending ReserveStock
        for (Reply reply : List.of(new StockReserved(), new PaymentCaptured(), new ShipmentFailed())) {
            Step step = next(s, reply);
            System.out.printf("%-12s + %-17s -> %-12s send %s%n", s, reply.getClass().getSimpleName(), step.state(), step.commands());
            s = step.state();
        }
    }
}
```

```
RESERVING    + StockReserved     -> CHARGING     send [ChargeCard]
CHARGING     + PaymentCaptured   -> SHIPPING     send [CreateShipment]
SHIPPING     + ShipmentFailed    -> COMPENSATING send [RefundCard, ReleaseStock]
```

The function decides; it doesn't do anything. Around it, the orchestrator must:

1. **Persist the state durably** after every transition, in a database table, before sending the commands. A crash then resumes the workflow instead of forgetting it. In-memory state is the classic mistake.
2. **Send commands reliably**, for example through the [outbox](info:outbox), in the same transaction as the state change.
3. **Make every command idempotent**, with an idempotency key built from the workflow id and the step (`order-4821:charge`), because commands will be retried and delivered twice.
4. **Time out.** A step that never answers must not leave the order in `CHARGING` forever. A timeout isn't a failure, though: the payment may have gone through and only the reply was lost. [Sagas](info:sagas) shows what to do instead of guessing.
5. **Compensate** on failure: for each step that already succeeded, send its undo command (a **compensation**, such as `RefundCard` for `ChargeCard`), in reverse order.
6. **Expose state** to support staff and customers: "your order is waiting for payment".
7. **Version the workflow**, because instances started under the old definition keep running after you deploy a new one.

## Hybrids are normal

Most real systems mix the two. **Orchestration inside a domain** (the order workflow, owned by the order team) and **choreography between domains** (the order domain publishes `OrderCompleted`; shipping, analytics and loyalty each react on their own). Each team's internal process stays coherent and visible, and no single coordinator knows the whole company.

## What goes wrong

- **Choreography for a long workflow**, ending in an untraceable web of events nobody owns.
- **Orchestration for simple fan-out**, adding a coordinator nobody needs.
- **No owner for a process** that crosses five services.
- **No timeouts**: orders stuck in "payment pending" forever.
- **Orchestrator state kept in memory**, lost on the first deploy.

## Summary

- Choreography: services react to each other's events; loose coupling, invisible process. Orchestration: a coordinator sends commands and tracks state; visible process, central dependency.
- Use choreography for independent reactions to a fact, orchestration for ordered steps with failure handling, and both together across and within domains.
- An orchestrator is a state machine; write the transition logic as a pure function and test it.
- Around it: persist state before acting, send commands reliably and idempotently, time out, compensate, expose state, and version the definition.
