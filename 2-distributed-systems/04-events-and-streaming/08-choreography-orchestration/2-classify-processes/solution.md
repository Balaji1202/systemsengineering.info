1. **Choreography.** Three independent reactions to `UserSignedUp`; none waits for another, and a failure in one shouldn't affect the others.
2. **Orchestration.** The steps depend on each other (no refund if ineligible, no restock before the refund is decided), and a failure halfway, such as the card refund failing after the item was restocked, needs explicit handling. That's a [saga](info:sagas).
3. **Orchestration, with a durable workflow.** It's long-running (days), has waits for humans and external checks, and support needs to answer "where is this customer in onboarding?". Timers and visible state are the whole point, which is what [workflow engines](info:workflow-engines) provide.
4. **Choreography.** Fan-out of one fact, `PriceChanged`, to independent caches and indexes. Each consumer is idempotent (set the price to X) and can catch up on its own.

A hybrid often falls out naturally: the refund orchestrator, when done, publishes `RefundCompleted`, and accounting and analytics react to it by choreography.
