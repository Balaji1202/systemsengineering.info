1. **Unknown.** The request may never have arrived, may have been processed with the response lost, or may still be in progress. A timeout tells you nothing about the outcome ([unreliable networks](info:unreliable-networks)).

2. Not `failed`. "Failed" would let someone propose a new refund (the unique index allows it), and both could end up executed. Leave the action in `executing` with an event recording the timeout, and retry **with the same idempotency key** (the action id) after a backoff. The provider either performs it once or returns the earlier result. Only a definite error from the provider (a 4xx saying the card is closed, say) is a real failure.

3. After the key window, the provider has forgotten the key, and a retry would be treated as a brand-new refund: a double payment if the first attempt had succeeded. The executor must stop retrying blindly well inside the window: if an action has been `executing` for longer than, say, 12 hours, move it to a `needs_review` state (or `failed` with a flag) and have the reconciler or a person look it up at the provider by your reference before anything else happens.

4. Make the request findable, then **look before you retry**:
   - Send your own reference (the action id) in a field the provider stores, such as metadata or a description.
   - Before each retry, query the provider for a refund with that reference on that payment. If one exists, record it and mark the action `succeeded`; if not, retry.
   - Run the nightly reconciler in both directions: actions marked succeeded without a provider record, and provider refunds without a matching action.

   There's still a small window (a refund in flight while you look), so space retries out longer than the provider's processing time, and route the leftovers to a human.
