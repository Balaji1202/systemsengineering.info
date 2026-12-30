```text
RUNBOOK: Orders API error budget burning fast
Owner: orders team · Last tested: <date>

SYMPTOM   More than 1.44% of POST /orders requests return 5xx, over the last hour
          and the last 5 minutes.
IMPACT    Customers can't place orders. Severity SEV2; SEV1 if the error ratio is above 20%.

FIRST     1. Dashboard "Orders / Overview": error ratio, p99, request rate, and the deploy
             markers. Did errors start right after a deploy or a flag change?
          2. kubectl -n orders get pods -l app=orders
             All Running and 1/1 ready? Restarts rising? Pods Pending?
          3. kubectl -n orders logs -l app=orders --tail=100 | grep -i error | head -20
             One repeated error? (database, timeout, NullPointerException...)

DECIDE    Started within 30 min of a deploy                -> ROLL BACK first, ask questions later
          Started when a feature flag was turned on        -> turn the flag OFF
          Errors are database timeouts or connection
            errors on every pod                            -> check Postgres dashboard; ESCALATE
          Pods restarting with OOMKilled                   -> runbook "Orders pods OOMKilled"
          Request rate far above normal                    -> runbook "Orders overload"

ROLL BACK kubectl -n orders rollout undo deployment/orders
          kubectl -n orders rollout status deployment/orders
          Then revert the image change in the deploy repository.

VERIFY    Error ratio below 0.1% for 10 minutes. The alert resolves on its own a few
          minutes later (5-minute window).

ESCALATE  Database errors: page the database on-call.
          Not improving 15 minutes after mitigation: page the orders tech lead.
          Post in #incidents every 30 minutes while SEV1 or SEV2.

NOTES     Rolling back is safe at any time: schema changes always use expand and
          contract, so the previous release works with the current schema.
```

Things worth checking in your own version: the first action is visible without scrolling; every command has the namespace and label; "roll back" comes before deep investigation when a deploy is the likely cause; and the note explains *why* a rollback is safe, so the reader doesn't hesitate.
