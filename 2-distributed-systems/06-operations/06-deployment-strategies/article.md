# Deployment strategies

Every deploy is a moment of risk: the new version of the orders service may have a bug that no test caught. There are a few standard ways to limit that risk: replace copies a few at a time, keep the old version running beside the new one, send only a small share of users to the new version first, or ship code switched off and turn it on later. Choosing among them is a core operations skill.

[Build once, promote everywhere](info:build-once-promote) produced one trusted image and a path to production. This article is about the last step on that path: replacing the running version with the new one, without hurting users, and with a fast way back.

## Four strategies

**Recreate.** Stop every old instance, then start the new ones. It's simple and it means downtime. It's acceptable for a batch worker, an internal tool, or a planned maintenance window.

**Rolling update.** Replace instances a few at a time: start a new one, wait until it's healthy, stop an old one, repeat. There's no downtime and little extra capacity is needed. The catch: during the rollout, **old and new versions serve traffic side by side**, so every change must work with both. This is the default in [Kubernetes](info:kubernetes).

**Blue-green.** Run two complete environments. "Blue" serves all traffic. Deploy the new version to "green", test it there, then switch all traffic at once (at the load balancer or DNS). Rolling back is switching back. The costs: double the capacity during the switch, and the switch is all or nothing, so a bug that tests missed reaches every user at the same moment.

**Canary.** Send a small slice of real traffic, say 1 percent, to the new version, and compare its error rate and latency with the old version's. If it looks healthy, raise the slice (5, 25, 50, 100 percent); if it degrades, route everything back. The name comes from the canaries miners carried to detect gas before it hurt people. A canary catches what tests can't (real traffic, real data, real scale) while limiting how many users are affected. It needs good metrics and a router that can split traffic by percentage.

| Strategy | Downtime | Extra capacity | Rollback | Users exposed to a bad version |
|---|---|---|---|---|
| Recreate | Yes | None | Slow: redeploy the old version | Everyone |
| Rolling | No | A little | Moderate: roll the old version back out | A growing share during the rollout |
| Blue-green | No | Double, briefly | Instant: switch back | Everyone, at once |
| Canary | No | A little | Fast: route back | A small slice |

Most teams use rolling updates by default, add canaries for services where a bad release is expensive, and keep blue-green for cases where both versions can't run at once.

## Rolling update arithmetic

A rolling update is governed by two numbers. Kubernetes calls each running copy of a service a **pod** ([Kubernetes](info:kubernetes) explains pods properly), and calls the two numbers:

- **`maxSurge`**: how many pods above the desired count may exist during the rollout (extra capacity).
- **`maxUnavailable`**: how many pods below the desired count may be not ready (lost capacity).

This program steps through a simplified model of the rollout: create new pods while the surge allows, delete old pods while enough ready pods remain, and let starting pods become ready.

```java
public class RollingUpdate {
    public static void main(String[] args) {
        int replicas = Integer.parseInt(args[0]);
        int maxSurge = Integer.parseInt(args[1]);
        int maxUnavailable = Integer.parseInt(args[2]);
        simulate(replicas, maxSurge, maxUnavailable);
    }

    static void simulate(int replicas, int maxSurge, int maxUnavailable) {
        int oldReady = replicas, newReady = 0, newStarting = 0;
        int step = 0;
        print(step++, oldReady, newReady, newStarting, "start");
        while (newReady < replicas || oldReady > 0) {
            // Scale up: total pods may not exceed replicas + maxSurge.
            int total = oldReady + newReady + newStarting;
            int create = Math.min(replicas + maxSurge - total, replicas - newReady - newStarting);
            if (create > 0) {
                newStarting += create;
                print(step++, oldReady, newReady, newStarting, "create " + create + " new");
            }
            // Scale down: ready pods may not drop below replicas - maxUnavailable.
            int delete = Math.min(oldReady + newReady - (replicas - maxUnavailable), oldReady);
            if (delete > 0) {
                oldReady -= delete;
                print(step++, oldReady, newReady, newStarting, "delete " + delete + " old");
            }
            // The starting pods pass their readiness probes.
            if (newStarting > 0) {
                newReady += newStarting;
                newStarting = 0;
                print(step++, oldReady, newReady, newStarting, "new pods ready");
            }
        }
    }

    static void print(int step, int oldReady, int newReady, int starting, String what) {
        System.out.printf("%2d  %-16s old %d  new %d (+%d starting)  ready %d  total %d%n",
                step, what, oldReady, newReady, starting, oldReady + newReady, oldReady + newReady + starting);
    }
}
```

With 3 replicas, `maxSurge: 1` and `maxUnavailable: 0`:

```bash
java RollingUpdate.java 3 1 0
```

```
 0  start            old 3  new 0 (+0 starting)  ready 3  total 3
 1  create 1 new     old 3  new 0 (+1 starting)  ready 3  total 4
 2  new pods ready   old 3  new 1 (+0 starting)  ready 4  total 4
 3  delete 1 old     old 2  new 1 (+0 starting)  ready 3  total 3
 4  create 1 new     old 2  new 1 (+1 starting)  ready 3  total 4
 5  new pods ready   old 2  new 2 (+0 starting)  ready 4  total 4
 6  delete 1 old     old 1  new 2 (+0 starting)  ready 3  total 3
 7  create 1 new     old 1  new 2 (+1 starting)  ready 3  total 4
 8  new pods ready   old 1  new 3 (+0 starting)  ready 4  total 4
 9  delete 1 old     old 0  new 3 (+0 starting)  ready 3  total 3
```

The "ready" column never drops below 3: capacity never dips, at the cost of one extra pod at a time. Now the opposite trade, `maxSurge: 0` and `maxUnavailable: 1`:

```bash
java RollingUpdate.java 3 0 1
```

```
 0  start            old 3  new 0 (+0 starting)  ready 3  total 3
 1  delete 1 old     old 2  new 0 (+0 starting)  ready 2  total 2
 2  create 1 new     old 2  new 0 (+1 starting)  ready 2  total 3
 3  new pods ready   old 2  new 1 (+0 starting)  ready 3  total 3
 4  delete 1 old     old 1  new 1 (+0 starting)  ready 2  total 2
 ...
```

No extra pods are ever needed, but the service runs on two thirds of its capacity for most of the rollout. Choose by asking which you can afford: a spare pod's worth of resources, or a dip in capacity. For a service already near its limits, the dip can turn a deploy into an outage.

The real controller reacts to events rather than stepping in lockstep, but it enforces the same two bounds. And notice what every step depends on: "new pods ready". If readiness is wrong, the arithmetic is meaningless. [Probes and zero-downtime rollouts](info:probes-rollouts) is about getting it right.

## Old and new run together

In a rolling update or a canary, some requests are served by the old version and some by the new one, sometimes for the same user within one session. Every change must be **compatible in both directions**: the old code must tolerate what the new code writes, and the new code must handle what the old code wrote. [API evolution](info:api-evolution) covers this for message formats and APIs. The hardest case is the database, because code can be rolled back and data usually can't.

### Database changes: expand and contract

Suppose you want to rename `orders.total` to `orders.total_cents`. A single release that renames the column breaks whichever version is still running: old pods query a column that no longer exists. The safe pattern spreads the change over several releases:

1. **Expand.** Add `total_cents` as a nullable column. Old code ignores it.
2. **Write both.** Deploy code that writes both columns and reads `total_cents`, falling back to `total` when it's null.
3. **Backfill.** Copy existing values into `total_cents` in small batches, with pauses, so the database and its replicas keep up.
4. **Read the new column only.** Once every row is backfilled and verified, deploy code that uses only `total_cents`.
5. **Contract.** In a later release, drop `total`.

At every step, the code that's running and the code that might be rolled back to both work with the schema that exists. It takes longer, and it never breaks.

```warn header="Schema changes that lock"
Some schema changes lock a table while they run: adding a column with a default that has to be written into every row on older databases, or creating an index the ordinary way. On a busy table that lock *is* an outage. In PostgreSQL, build indexes with `CREATE INDEX CONCURRENTLY`, and check what lock any migration takes before running it on a large table. [Flyway](https://balaji1202.github.io/java.info/flyway.html) runs migrations, but it doesn't make them safe.
```

## Feature flags: deploy is not release

A **feature flag** is a runtime switch that turns a code path on or off without a deploy. It separates two things that are easy to confuse:

- **Deploy**: the new code is running in production.
- **Release**: users can see the new behavior.

With flags you can deploy continuously, with new features switched off, and release gradually: to employees, then 1 percent of users, then everyone. If something goes wrong, turning the flag off takes seconds and needs no rollback. [Ship behind a flag](info:ship-behind-a-flag) builds this, including how to assign users to a percentage consistently with a stable hash.

Flags need discipline:

- The **off path should be the old, tested behavior**, and it should be the default.
- **Remove flags** once a feature is fully released. An old flag is an untested code path waiting for someone to flip it.
- **Never reuse a flag's name** for a new purpose. [Incident case studies](info:incident-case-studies) includes a trading firm that lost more than $400 million in 45 minutes partly because of exactly that.

## Watch the rollout, automatically

A rollout should watch its own health. Before deploying, define:

- **The signals**: error ratio, p99 latency, saturation, and one business signal (checkout success, jobs completed).
- **The comparison**: the new version against the old one over the same period, not against a fixed number. A canary with 0.4 percent errors is fine if the baseline also has 0.4 percent.
- **The threshold and the duration**: for example, "roll back if the canary's error ratio is more than twice the baseline's for 5 minutes, with at least 500 requests". The minimum count matters: 1 error in 10 requests is 10 percent, and it means nothing.

Tools like Argo Rollouts and Flagger automate this on Kubernetes. Without them, a person watching a dashboard for the first half hour is a legitimate process, as long as it's written down: who watches, what they look at, and the exact rollback command.

```smart header="Deploy often, and when people are around"
"Never deploy on Friday" is the wrong lesson from a real problem. Frequent small deploys are *safer* than rare big ones. The real rule: deploy when the people who can respond are available, and make rollback so quick that a bad deploy is a five-minute event.
```

## Summary

- Recreate is simple with downtime; rolling updates replace instances gradually; blue-green switches everything at once with instant rollback; canaries expose a small slice of real traffic first.
- `maxSurge` buys safety with extra capacity; `maxUnavailable` saves capacity by accepting a dip. Both depend on correct readiness.
- During rolling and canary deploys, old and new versions run together, so every change must be compatible in both directions.
- Change schemas with expand and contract over several releases; never ship a destructive change with the code that needs it.
- Feature flags separate deploy from release. Default to the old path, remove flags when done, and never reuse a flag's name.
- Define rollback signals, comparisons, thresholds and minimum traffic before the rollout, and automate them where you can.
