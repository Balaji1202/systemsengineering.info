One timeline (time goes down):

```
Worker A                           Database                         Worker B
claim: attempt 1, lease 10 s
...runs the job...
stillOwnLease: yes (attempt 1)
-- GC pause, 15 seconds --
                                   A's lease expires
                                                                    claim: attempt 2
                                                                    runs the job
                                                                    markSucceeded: result B
-- A resumes --
markSucceeded: result A            result B overwritten by result A
```

The check was true when it ran and false by the time A acted on it. Nothing A can do in its own code closes that gap, because the pause can happen between any two lines.

The fix is to make the check and the write one atomic statement, with the token in the `WHERE` clause:

```sql
UPDATE jobs SET status = 'succeeded', result = ?
WHERE id = ? AND lease_owner = ? AND attempts = ? AND status = 'running'
```

and to treat "0 rows updated" as "I'm stale, discard my result". That's exactly what `succeed()` does.
