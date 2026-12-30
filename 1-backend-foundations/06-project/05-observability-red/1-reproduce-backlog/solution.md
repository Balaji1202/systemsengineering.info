A script (with the API on port 8080):

```bash
( end=$((SECONDS+30))
  while [ $SECONDS -lt $end ]; do
    curl -s -o /dev/null -X POST localhost:8080/jobs -d '{"kind":"sleep","payload":{"ms":1000}}' &
    sleep 0.125
  done ) &

for t in $(seq 10); do
  sleep 3
  echo "t=$((t*3)) $(curl -s localhost:8080/metrics | grep -E '^jobs_(ready|oldest)' | tr '\n' ' ')"
done
```

and, in another terminal at about t=15, `SLOTS=8 METRICS_PORT=9092 java -cp "$CP" Worker`.

The prediction: capacity is 2 slots ÷ 1 s = 2 jobs per second, arrivals are about 8 per second (a bit less in practice, since each `curl` takes time), so the backlog grows by about 6 per second and the oldest job's age grows by roughly 3 seconds every 3 seconds. With 10 slots, capacity is 10 per second, slightly above arrivals, so the backlog shrinks by about 2 per second; when submissions stop, it drains at 10 per second.

Our run matched: `jobs_ready` went 17, 34, 51, 68 in the first 12 seconds, then fell slowly, then quickly once submissions stopped. The general rule is Little's law and simple subtraction: a queue grows at (arrival rate − service rate), and only adding capacity or shedding load shrinks it. [Latency, throughput and queueing](info:latency-throughput-queueing) develops this properly.
