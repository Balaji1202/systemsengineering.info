| What fails | What happens | Detected by | Recovers by |
|---|---|---|---|
| Kafka down | Orders still succeed; outbox rows pile up unpublished | Outbox age alert | Relay publishes the backlog when Kafka returns; consumers catch up |
| Relay down or stuck | Same as above | Outbox age alert | Restart the relay; rows are still unpublished, so nothing is lost |
| Relay dies after publishing, before marking | The batch is published again | Duplicates-skipped counter rises | Consumer's dedup by event id and the unique key on `invoices.order_id` |
| Invoicing consumer down | Lag and time lag grow; invoices are late | Time-lag and "consumer stuck" alerts | Restart; it resumes from the committed offset. Retention must exceed the longest plausible outage |
| Consumer slow (PDF rendering got slower) | Lag grows steadily | Lag-growth and end-to-end latency alerts | Add consumers up to the partition count, or speed up rendering; compute drain time per partition |
| Poison message (bad amount) | After retries, parked on the dead-letter topic; partition continues | Dead-letter alert | Fix the cause, replay from the dead-letter topic |
| Duplicate delivery (rebalance, replay) | Second delivery is skipped | Duplicates-skipped counter | Dedup table in the same transaction as the invoice row |
| PDF storage down | Processing fails for every record, not one: dead-lettering them all would be wrong | Error-rate alert by error type | Treat as a dependency outage: pause and retry with backoff, don't dead-letter; lag grows and recovers afterwards |
| Consumer crashes after storing the PDF, before the DB commit | Orphan PDF file, no invoice row; redelivered and rendered again | Storage reconciliation (files with no row) | Deterministic file name from the order id, so the retry overwrites the same file |
| Flag turned off with events in the topic | New orders take the old path; queued events still arrive | Rollback checklist | Decide up front: the consumer applies queued events (they're for orders that had no inline invoice) and must not create a second invoice for orders the old path handled; the unique key on `order_id` guarantees it |
| Events lost by a bug | Orders without invoices; all technical metrics green | Reconciliation: orders older than 10 minutes with no invoice | Republish outbox rows for those orders; the consumer is idempotent |
