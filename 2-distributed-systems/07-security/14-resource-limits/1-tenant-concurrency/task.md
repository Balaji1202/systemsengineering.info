importance: 4

---

# Three sandboxes per tenant

Per-run limits don't stop one tenant from starting a hundred runs at once. Write `TenantLimiter.tryRun(String tenant, Runnable run)` that allows at most three concurrent runs per tenant and refuses the fourth immediately (the API would answer `429 Too Many Requests`), without affecting other tenants.

Test it: fire 50 runs for one tenant over a quarter of a second, each taking 100 ms, and record the peak concurrency you observed inside the runs.
