1. **Expand the schema.** Add `buyer_id` as an optional field. Register it; it's a backward and forward compatible change.
2. **Producer writes both.** Every new event carries `customer_id` and `buyer_id` with the same value. Old consumers keep reading `customer_id`; nothing changes for them.
3. **Migrate consumers, one at a time.** Each reads `buyer_id` if present and falls back to `customer_id` if not. The fallback matters: events written before step 2 are still in the topic, and analytics replays them.
4. **Wait for the old events to expire.** Once every consumer is migrated, the producer must keep writing `customer_id` until no event without `buyer_id` can be read any more: here, 30 days after step 2 began. If the topic is compacted or kept forever, that day never comes, and consumers keep the fallback permanently.
5. **Contract.** Stop writing `customer_id` and mark it removed in the schema. Never reuse the name for something else.
6. **Clean up** the fallback in consumers once no old events remain.

At no point does a single release both add `buyer_id` and remove `customer_id`: that's the one-step rename that breaks every consumer not deployed in the same minute.
