**Workflow steps** for run `order-<id>`:

1. Activity: reserve stock.
2. If the total exceeds 1,000 euros: wait for the signal `approval` **or** a 3-day timer, whichever comes first.
3. On approval: activity charge card, then continue to shipping. On timeout or rejection: activity release stock, activity notify the customer, finish as cancelled.

**Routing the webhook.** The webhook handler verifies the request, then sends the signal `approval` with the decision to the workflow id `order-<id>` taken from the payload, and returns 200. The handler holds no state of its own.

**Duplicate webhooks.** The workflow takes the first `approval` signal and moves on; a second one arrives at a run that's no longer waiting for it and is ignored (or recorded and ignored). If the engine supports signal ids, use the internal tool's event id to drop exact duplicates. Either way, the charge activity runs once per run, with the idempotency key `order-<id>:charge`.

**Crash while waiting.** Nothing is lost. The timer and any received signal are in the history. When a worker picks the run up again, it replays the reservation from history, sees whether the signal arrived or the timer fired, and continues. While waiting, no worker needs to be running at all.

**Without an engine**, the same behavior needs: an `orders.status = 'awaiting_approval'` column with an `approval_due_at`, a webhook handler that updates the row conditionally (`WHERE status = 'awaiting_approval'`) and writes an outbox event, a sweeper job that cancels rows past `approval_due_at` (with `SKIP LOCKED` so two sweepers don't both cancel), and consumers that charge or release stock idempotently. It's entirely doable with this chapter's tools, and it's exactly the code an engine writes for you; for one such flow, hand-written is fine, for ten, an engine starts to pay for itself.
