importance: 4

---

# Survive an orchestrator crash

Persist saga progress in Postgres so that an orchestrator crash resumes sagas instead of forgetting or restarting them:

- A table `sagas (id, next_step, status)` holds each saga's position.
- The orchestrator loads every running saga and, for each step from `next_step` on, calls the (idempotent) service with the key `saga-<id>:<step>`, then records the step as done.
- Crash it with 10 percent probability before each call and between each call and its recording. On a crash, "restart" by running the orchestrator again from the database state.

Start 100 sagas with three steps each. At the end, every saga must be completed, and every service must have applied each effect exactly 100 times, however many calls were made.

Keep the services as in-memory objects that survive the orchestrator's crashes, like remote services would.
