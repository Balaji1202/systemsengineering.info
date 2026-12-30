A script, assuming the API runs on port 8080 and `CP` holds the classpath (`target/classes:target/dependency/*`):

```bash
for i in $(seq 12); do
  curl -s -o /dev/null -X POST localhost:8080/jobs -d '{"kind":"sleep","payload":{"ms":3000}}'
done
WORKER_NAME=A SLOTS=4 LEASE_SECONDS=2 java -cp "$CP" Worker > a.log & A=$!
sleep 1.5
kill -9 $A
WORKER_NAME=B SLOTS=4 LEASE_SECONDS=2 java -cp "$CP" Worker > b.log &
```

The questions, in SQL:

```sql
SELECT attempts, count(*) FROM jobs GROUP BY attempts ORDER BY attempts;
SELECT count(*) FROM runs;
SELECT worker, count(*) FROM runs GROUP BY worker;
```

Our run:

```
 attempts | count          count          worker | count
----------+-------        -------        --------+-------
        1 |     8            16           A      |     4
        2 |     4                         B      |    12
```

A started 4 jobs and died. Their leases ran out 2 seconds later, and B claimed them again as attempt 2, while also running the 8 jobs nobody had touched. 16 executions started, 12 completions were recorded (`SELECT count(*) FROM jobs WHERE status = 'succeeded'` is 12). Whatever A's 4 handlers did before the kill happened, and then happened again: execution is at-least-once.
