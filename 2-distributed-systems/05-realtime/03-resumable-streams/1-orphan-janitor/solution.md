One statement: a data-modifying CTE does the conditional update and the insert together.

```sql
WITH stuck AS (
    UPDATE runs
    SET status = 'failed', last_seq = last_seq + 1
    WHERE status = 'running'
      AND NOT EXISTS (
          SELECT 1 FROM run_events e
          WHERE e.run_id = runs.id AND e.created_at > now() - interval '30 seconds')
    RETURNING id, last_seq
)
INSERT INTO run_events (run_id, seq, type, data)
SELECT id, last_seq, 'done', '{"status":"failed","reason":"no progress for 30 s"}'
FROM stuck
RETURNING run_id, seq, type;
```

After starting run 126, killing the server and waiting 30 seconds:

```
 run_id | seq | type
--------+-----+------
    126 |   7 | done
(1 row)
```

The second run of the janitor returns no rows: the run is no longer `running`, so the update skips it. The janitor is idempotent.

It can't break the "exactly one ending" rule, for the same reason everything else can't: it changes state only through `UPDATE ... WHERE status = 'running'`. If a cancel or the worker's own `done` got there first, the janitor's update matches nothing. If the janitor gets there first, the worker's next `append` finds `failed` and stops, and a later cancel answers `{"cancelled":false}`. Whoever wins, the run gets one final state and one `done` event.

What it *can* do is fail a run that was alive but quiet, which is the real weakness of this approach.

"No event for 30 seconds" is a guess. A healthy worker on a step that legitimately takes two minutes looks exactly like a dead one, and gets its run failed underneath it. A **lease** is an explicit promise: the worker renews it, say every 10 seconds, even during long steps, so an expired lease really means the worker stopped renewing. [Workers, leases and fencing tokens](info:workers-leases) builds it, with fencing tokens so a worker that wakes up late can't write.
