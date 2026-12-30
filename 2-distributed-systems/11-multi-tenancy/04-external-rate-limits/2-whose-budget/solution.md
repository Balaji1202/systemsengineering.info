1. **Key: provider, method and workspace** (`chat:messages.list:T0123`). Per tenant (per connected workspace), so one tenant can only exhaust its own. Round-robin keeps it from affecting others in your queues; per-key pausing on 429 keeps it from wasting workers.

2. **Key: your project** (`drive:project`). Shared by every tenant: this is the one where a single tenant's backfill can starve everyone. Fair scheduling across tenants matters most here, together with priority lanes and headroom so interactive calls always find tokens. Watch it closely and ask the provider for more when you approach it.

3. **Key: the org, per day** (`crm:org:00D5e...:daily`). Per tenant, but shared with the *customer's other integrations*, which you can't see. Your view of how much is left is optimistic. Read the remaining-quota headers or usage endpoint if the provider has one, give backfill a daily allowance well below the limit, and stop non-interactive work early. A customer whose other tools stop working because your import used their whole daily quota will not be happy, even though you stayed "within limits".

4. **Key: the token, as a concurrency limit**, not a rate. A semaphore per connection (shared between workers, for example a counter in Redis with a lease) rather than a token bucket. Per tenant, or per user for per-user connections.

5. **Key: provider, endpoint and user** (`crm:search:user:42`). Per user, so it's the user's own budget, and it's small: 10 per minute is easy to hit with an agent that searches in a loop. Make the search tool cache results within a run, tell the agent how many searches it has left, and return a clear "rate-limited, retry in N seconds" instead of failing.
