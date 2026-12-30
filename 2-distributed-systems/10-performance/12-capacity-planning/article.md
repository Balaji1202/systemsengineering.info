# Capacity planning

You've sized things before: how many build agents for the CI queue, which CDN plan for a launch. You asked how much traffic to expect, how much one unit handles, and added some margin. Capacity planning for a service is the same arithmetic, made sharper by what [queueing](info:latency-throughput-queueing) taught us: a server must run on the **flat part** of its latency curve, with headroom for bursts, failures, and growth.

## The inputs

1. **Demand.** The **peak** request rate per endpoint, not the average. Include growth and known spikes (launches, marketing emails, seasonal peaks). Peaks of 3 to 10 times the daily average are common.
2. **Cost per request.** CPU time, memory, database queries, and bytes, from profiles and metrics.
3. **Capacity per unit.** How many requests per second one instance sustains **while meeting the latency goal**, measured with an open-loop ramp ([Load testing](info:load-testing)). That's the rate at the knee, not the rate where it falls over.
4. **Targets.** The latency SLO and the availability goal.
5. **Failure model.** What you must survive while still meeting the SLO: one instance down, one zone down, a deploy in progress.

## Finding the sustainable rate

Run the ramp and mark three points:

- the **sustainable rate**: the highest rate at which the SLO still holds,
- the **knee**: where the p99 starts to climb steeply,
- the **breaking point**: where errors start.

The ramp in [Load testing](info:load-testing) (task 2) did this for a small server with 4 workers and a 10 ms handler:

```
rate      p99
100/s     20.9 ms
200/s     17.6 ms
250/s     17.4 ms
300/s     28.1 ms
350/s    478.5 ms   (queue growing without limit)
```

With an SLO of "p99 under 50 ms", the sustainable rate is about 300 per second. You don't plan to run it at 300. At the knee, a burst or a slow dependency pushes it over the edge. Plan to run at **60 to 70%** of the sustainable rate: about 200 per second per instance. Databases usually get lower targets than stateless services, because their latency bends earlier and they're much harder to add.

```warn header="The breaking point isn't capacity"
"It handled 350 requests per second before it fell over" is not a capacity number. At 350 per second the p50 was already 400 ms and growing. Capacity is the rate at which the service still meets its goal, minus headroom.
```

## The arithmetic

```text
instances = ceil(peak rate / rate per instance at target utilization)

Peak 4,000 req/s, 200 req/s per instance at target utilization:
    4,000 / 200 = 20 instances

Survive the loss of one zone out of three:
    the remaining two zones must carry the whole peak
    20 / (2/3) = 30 instances, 10 per zone
```

Always compute the number **after the failure**. If you run 20 instances spread over three zones and a zone goes down, the remaining 13 or 14 get 50% more traffic each, which pushes them past the knee: the zone outage becomes a latency outage everywhere. Survive one instance loss with N+1, one zone loss as above, and add room for a rolling deploy that takes some instances out at a time.

## Little's law for the dependencies

Instances are the easy part. Every instance brings its own pools, and they add up at the shared dependencies.

Concurrency needed at a dependency = rate × time per call. At 4,000 requests per second with 2 database queries each, and 5 ms per query including the network:

```text
4,000 × 2 × 0.005 = 40 queries in flight on average
```

Thirty instances with a pool of 10 each can open 300 connections, far more than the 40 needed, and probably more than the database should run at once. Thirty instances with a pool of 1 can't absorb a burst. Capacity planning finds these mismatches before production does. [Connection pooling](info:connection-pooling) covers how to size the pools, and when to put PgBouncer in between.

## The database is usually the real limit

Stateless services scale out by adding instances. The primary database doesn't: it's one machine taking all the writes. Estimate its load directly:

```text
database queries per second = queries per request × peak request rate
```

Compare it with a measured capacity for the database's hardware and your query mix. When you're close, the options are (roughly in order of cost): fewer queries per request (fix [N+1](info:n-plus-one), cache, batch), read replicas for reads that tolerate lag ([Replication](info:replication)), a bigger machine, moving hot paths elsewhere, and [partitioning](info:partitioning). All of them take time, so plan database capacity earlier and more conservatively than the stateless tier.

## When adding workers makes it slower

Throughput doesn't grow forever with concurrency. Two effects limit it:

- **Contention**: part of the work is serial (a lock, a single disk, one primary). Amdahl's law: if 10% of each request is serial, no amount of parallelism gives more than 10 times the throughput.
- **Coherency**: workers must coordinate with each other (cache lines bouncing between cores, locks handed around, database processes sharing buffers), and that cost grows with the *square* of the number of workers.

Neil Gunther's **Universal Scalability Law** (USL) puts both into one formula for throughput `X` at concurrency `N`:

```text
X(N) = λN / (1 + α(N − 1) + βN(N − 1))

λ  throughput of one worker
α  contention (the serial fraction)
β  coherency (the cost of workers talking to each other)
```

With `β = 0` it's Amdahl's law: throughput rises toward a ceiling. With `β > 0`, throughput **peaks and then falls**, which is exactly what the pool sweep in [Connection pooling](info:connection-pooling) measured: a pool of 4 did 11,425 queries per second, a pool of 32 did 5,376. Fitting `α` and `β` to a handful of measurements predicts where the peak is (`N = √((1 − α) / β)`), which is useful for sizing pools and thread counts. Task 3 tries it.

## Headroom, autoscaling, and cost

- **Headroom for the unknown.** Forecasts are wrong. 30 to 50% above the forecast peak is common when growth is uncertain.
- **Autoscaling** follows slow changes well and sudden spikes badly: a new instance needs time to start, warm its JIT, and fill its caches. Keep a **minimum** that covers normal peaks, a **maximum** that protects your dependencies and your budget (autoscaling the app to 200 instances won't help if the database can take 50 instances' worth of connections), and scale on a signal that leads saturation, such as in-flight requests or queue length, rather than CPU alone.
- **Cost.** Express capacity as **cost per 1,000 requests** at target utilization. It makes optimizations comparable with buying instances: a change that doubles throughput per instance halves the instance bill.

## Keep the plan alive

Capacity plans rot. Re-run the load test after significant changes, compare the plan with real peaks, track headroom as a metric (peak utilization over the last 30 days), and review the plan on a schedule. Test the failure model for real: take a zone's worth of instances out during a quiet peak (a game day) and watch whether the SLO holds.

## Summary

- Plan for the peak, measured per instance with an open-loop ramp, at the rate where the SLO still holds, then run at 60 to 70% of that.
- Compute instance counts after the failure you must survive: losing one of three zones means the other two carry the peak.
- Sum pools across instances and compare with what the shared dependencies can run, using Little's law.
- The primary database is usually the real limit: estimate its queries per second at peak and plan it early.
- The Universal Scalability Law explains why throughput can peak and fall as concurrency grows; fit it to measurements to predict the peak.
- Leave headroom, cap autoscaling to protect dependencies, express capacity as cost per 1,000 requests, and re-test the plan regularly.
