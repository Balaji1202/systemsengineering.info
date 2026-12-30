1. The second insert fails on `one_refund_per_order`:

   ```
   ERROR:  duplicate key value violates unique constraint "one_refund_per_order"
   DETAIL:  Key (target)=(A-10456) already exists.
   ```

   After `UPDATE actions SET status = 'rejected' WHERE target = 'A-10456'`, the second insert succeeds. The index only covers live refunds (`status NOT IN ('rejected', 'expired', 'failed')`): a rejected or failed refund didn't move money, so a new proposal for the same order is legitimate, for example after the customer sends a photo of the damage.

2. and 3.

   ```sql
   INSERT INTO actions (run_id, kind, target, amount_cents, params, on_behalf_of, status, policy_reason, decided_by)
   SELECT gen_random_uuid(), 'refund', 'B-' || g, 4000, '{}', 'c-' || g, 'succeeded', 'within auto limit', 'policy'
   FROM generate_series(1, 40) g;

   SELECT count(*) AS refunds, sum(amount_cents) / 100 AS dollars,
          sum(amount_cents) > 100000 AS breaker_open
   FROM actions
   WHERE kind = 'refund'
     AND decided_by = 'policy'
     AND status IN ('approved', 'executing', 'succeeded')
     AND created_at > now() - interval '1 hour';
   ```

   ```
    refunds | dollars | breaker_open
   ---------+---------+--------------
         40 |    1600 | t
   ```

   With the breaker open, the action service inserts new refunds as `pending_approval` with `policy_reason = 'hourly auto-approval limit reached'`, and pages someone: a sudden jump to three times the normal rate deserves a look.

   Two details worth noticing. The query counts `approved` and `executing` too, not just `succeeded`, so a burst of actions still in flight counts against the limit. And two concurrent proposals can both see $990 and both pass; for a hard limit, take an advisory lock (`pg_advisory_xact_lock`) around the check and the insert, or keep a running total row updated in the same transaction. For a circuit breaker, a small overshoot is usually acceptable.
