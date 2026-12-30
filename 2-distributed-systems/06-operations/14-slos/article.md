# SLOs, error budgets and burn-rate alerts

"Is the orders service reliable?" is a question nobody can answer until it becomes a number: "99.9 percent of checkout requests succeed in under 300 ms, measured over 30 days". That number is a **service level objective** (SLO), measured continuously and understood by product and engineering alike. SLOs come with an **error budget**, which turns reliability from an endless argument ("we need to be more stable" against "we need to ship faster") into a number both sides can spend.

[Observability with RED metrics](info:observability-red) gave the service request rates, error counts and latency histograms. This article decides what "reliable enough" means in terms of those numbers, and how to alert on it without paging people for every blip.

## The vocabulary

- **SLI** (service level indicator): a measurement of something users care about, expressed as **good events divided by valid events**. "The fraction of `POST /orders` requests that succeed." "The fraction that complete in under 300 ms." "The fraction of jobs that start within 10 seconds of being queued."
- **SLO** (service level objective): a target for an SLI over a time window. "99.9 percent of `POST /orders` requests succeed, measured over 30 days."
- **SLA** (service level agreement): a promise in a contract, with consequences such as service credits. Your internal SLO should be stricter than any SLA, so you notice trouble before it costs money.
- **Error budget**: the failure the SLO allows, `1 − SLO`. With a 99.9 percent SLO, 0.1 percent of requests may fail.

## Why not 100 percent?

A 100 percent target is impossible: networks drop packets, disks fail, deploys have bugs, and dependencies have their own outages. Chasing it is also ruinously expensive: a common rule of thumb says each extra "nine" costs about ten times more engineering than the one before, because every source of failure has to be removed or automated away. Worst of all, it forbids change, because every deploy carries some risk.

An SLO states how much unreliability is **acceptable**, and the error budget is the room that leaves for risk: new features, experiments, migrations. While budget remains, ship. When it's nearly spent, slow down and invest in reliability. The old conflict becomes a shared rule.

Users are the reason the number isn't arbitrary. If the mobile network between a user and your service fails one request in a hundred, nobody can tell 99.99 from 99.999 percent on your side. Pick the target users would notice dropping below.

## What a budget looks like

```java
import java.math.BigDecimal;
import java.math.MathContext;

public class ErrorBudget {
    public static void main(String[] args) {
        double minutesPerMonth = 30 * 24 * 60;                      // a 30-day window
        System.out.println("SLO       budget    allowed downtime in 30 days");
        for (double slo : new double[] {0.99, 0.995, 0.999, 0.9995, 0.9999}) {
            double budget = 1 - slo;
            System.out.printf("%-8s  %-8s  %.1f minutes%n",
                    pct(slo), pct(budget), budget * minutesPerMonth);
        }

        System.out.println();
        double slo = 0.999;
        for (double errorRate : new double[] {0.001, 0.005, 0.0144, 0.06}) {
            double burnRate = errorRate / (1 - slo);
            double daysToEmpty = 30 / burnRate;
            System.out.printf("error rate %-6s -> burn rate %4.1fx -> budget gone in %.1f days%n",
                    pct(errorRate), burnRate, daysToEmpty);
        }
    }

    static String pct(double x) {
        return new BigDecimal(x * 100).round(new MathContext(4)).stripTrailingZeros().toPlainString() + "%";
    }
}
```

The first half of the output:

```
SLO       budget    allowed downtime in 30 days
99%       1%        432.0 minutes
99.5%     0.5%      216.0 minutes
99.9%     0.1%      43.2 minutes
99.95%    0.05%     21.6 minutes
99.99%    0.01%     4.3 minutes
```

At 99.9 percent, the whole month allows 43 minutes of complete outage. At 99.99, four minutes: less than it takes a human to wake up, read the alert and open a laptop. A 99.99 percent service needs automation that detects and fixes problems without people.

For request-based SLOs, the same percentage applies to requests, which is usually fairer than counting minutes: at 99.9 percent, one request in a thousand may fail, whether the failures come from one bad hour or are spread across the month.

## Choosing good SLIs

- **Measure what users experience**, not internal causes. Request success and latency for key user journeys, data freshness for pipelines, time-to-start for job queues. Not CPU, not "the database is up".
- **Measure as close to the user as you can.** At the load balancer or ingress, or with synthetic checks from outside, rather than deep inside a service that may be healthy while users fail.
- **Count good events over valid events.** A `400 Bad Request` caused by the client's malformed input isn't your failure; exclude 4xx responses (except ones that are really yours, such as `429 Too Many Requests` from your own overloaded rate limiter).
- **Keep it to a few per service.** Typically availability, latency, and, for queues and pipelines, freshness.

For an orders service with a background job queue (like the one in [Workers and leases](info:workers-leases)), a reasonable set:

1. **Availability**: the fraction of `POST /orders` requests that don't return a 5xx. Target 99.9 percent over 30 days.
2. **Latency**: the fraction of `POST /orders` requests that complete in under 300 ms. Target 99 percent over 30 days.
3. **Freshness**: the fraction of jobs that start within 10 seconds of becoming ready. Target 99 percent over 30 days.

Latency SLIs are phrased as a fraction too ("under 300 ms"), not as a percentile ("p99 under 300 ms"). Fractions add up across instances and time windows; percentiles don't.

In PromQL, with the request counter and histogram from [Observability with RED metrics](info:observability-red), the first two are:

```text
# availability: good / valid over 30 days
sum(rate(http_requests_total{route="/orders", method="POST", code!~"5.."}[30d]))
/
sum(rate(http_requests_total{route="/orders", method="POST"}[30d]))

# latency: requests under 300 ms / all requests
sum(rate(http_request_duration_seconds_bucket{route="/orders", method="POST", le="0.3"}[30d]))
/
sum(rate(http_request_duration_seconds_count{route="/orders", method="POST"}[30d]))
```

The latency query only works if 0.3 seconds is one of the histogram's bucket boundaries. Choose buckets with your SLO thresholds in mind.

## Burn rate: how fast you're spending

The obvious alert, "page when the error ratio is above 0.1 percent", is bad in both directions. It fires on a one-minute blip that costs nothing, and a steady 0.2 percent never looks dramatic while it quietly empties the month's budget in two weeks.

The better question is how fast the budget is being spent. The **burn rate** is the observed error ratio divided by the budget. A burn rate of 1 uses the budget exactly over the window; 2 uses it in half the time. The second half of the program's output:

```
error rate 0.1%   -> burn rate  1.0x -> budget gone in 30.0 days
error rate 0.5%   -> burn rate  5.0x -> budget gone in 6.0 days
error rate 1.44%  -> burn rate 14.4x -> budget gone in 2.1 days
error rate 6%     -> burn rate 60.0x -> budget gone in 0.5 days
```

Burn rate tells you how urgent a problem is. Google's SRE workbook popularized these thresholds, and they're a sensible start:

- **Page** a human when the burn rate is above **14.4** (2 percent of a 30-day budget gone in one hour).
- **Open a ticket** for working hours when the burn rate is above **1** over several days (on track to miss the SLO).

## Two windows: fast to fire, fast to reset

Over what period do you measure the burn rate? A short window reacts quickly but fires on blips. A long window ignores blips but keeps firing for an hour after the problem is fixed. The common answer uses **both**: page when the burn rate is above 14.4 over the last hour **and** over the last 5 minutes.

This simulation runs four hours of minute-by-minute error ratios through three alert rules. Normal traffic has 0.05 percent errors; at minute 30 there's a 3-minute blip at 5 percent; from minute 90 to 130 there's a real incident at 3 percent:

```java
public class BurnAlert {
    static final double BUDGET = 0.001;          // 99.9% SLO
    static final double PAGE_BURN = 14.4;

    public static void main(String[] args) {
        int minutes = 240;
        double[] errorRatio = new double[minutes];  // one value per minute, equal traffic each minute
        for (int m = 0; m < minutes; m++) {
            errorRatio[m] = 0.0005;                  // normal: 0.05% errors
            if (m >= 30 && m < 33) errorRatio[m] = 0.05;    // a 3-minute blip at 5%
            if (m >= 90 && m < 130) errorRatio[m] = 0.03;   // a 40-minute incident at 3%
        }

        boolean shortOnly = false, longOnly = false, both = false;
        for (int m = 0; m < minutes; m++) {
            double burn5m = average(errorRatio, m, 5) / BUDGET;
            double burn1h = average(errorRatio, m, 60) / BUDGET;
            shortOnly = report("5m window only ", shortOnly, burn5m > PAGE_BURN, m);
            longOnly = report("1h window only ", longOnly, burn1h > PAGE_BURN, m);
            both = report("1h AND 5m      ", both, burn1h > PAGE_BURN && burn5m > PAGE_BURN, m);
        }
    }

    // Average error ratio over the last `window` minutes, ending at minute `end`.
    static double average(double[] values, int end, int window) {
        double sum = 0;
        int start = Math.max(0, end - window + 1);
        for (int i = start; i <= end; i++) sum += values[i];
        return sum / window;
    }

    static boolean report(String rule, boolean wasFiring, boolean firing, int minute) {
        if (firing && !wasFiring) System.out.printf("minute %3d  %s FIRES%n", minute, rule);
        if (!firing && wasFiring) System.out.printf("minute %3d  %s resolves%n", minute, rule);
        return firing;
    }
}
```

```
minute  31  5m window only  FIRES
minute  36  5m window only  resolves
minute  92  5m window only  FIRES
minute 118  1h window only  FIRES
minute 118  1h AND 5m       FIRES
minute 132  5m window only  resolves
minute 132  1h AND 5m       resolves
minute 161  1h window only  resolves
```

Read it rule by rule:

- **5 minutes only** paged for the blip at minute 31, for a problem that cost almost nothing and fixed itself. Do that a few times a week and people stop trusting pages.
- **1 hour only** ignored the blip, but after the incident ended at minute 130 it kept firing until minute 161, half an hour of paging about a problem that no longer exists.
- **Both** ignored the blip, fired during the incident, and resolved two minutes after it ended.

The incident took 28 minutes to page because a 3 percent error ratio is a burn rate of 30, and the one-hour average needs a while to climb past 14.4. A full outage (a burn rate of 1,000 at 100 percent errors) would page within a minute. The alert's speed scales with severity, which is the point.

In PromQL, the page rule for the availability SLO is:

```text
(
  sum(rate(http_requests_total{route="/orders", code=~"5.."}[1h]))
  / sum(rate(http_requests_total{route="/orders"}[1h]))
) / 0.001 > 14.4
and
(
  sum(rate(http_requests_total{route="/orders", code=~"5.."}[5m]))
  / sum(rate(http_requests_total{route="/orders"}[5m]))
) / 0.001 > 14.4
```

The ticket rule has the same shape with a burn rate of 1 over 3 days and 6 hours. Tools such as Sloth and Pyrra generate these rules from a short SLO definition, so you don't write them by hand for every service.

```warn header="Low traffic breaks ratios"
At 3 a.m. a service might get 20 requests in 5 minutes. One failure is a 5 percent error ratio and a burn rate of 50. For low-traffic services, require a minimum number of requests in the window before the alert can fire, or use longer windows, or add synthetic traffic so that there's always something to measure.
```

## Using the budget to decide

An SLO nobody uses for decisions is just a number on a slide. Agree in advance, in writing, what the team does at each budget level. A **budget policy** might say:

- **More than half the budget left**: ship normally; this is the room for risky changes and experiments.
- **Less than a quarter left**: risky releases need a rollback plan reviewed by a second person; reliability work moves up the backlog.
- **Budget spent**: only fixes and reliability work ship until the 30-day window recovers; a review of what consumed the budget is written.
- **Budget always mostly unused**: the SLO may be too loose for users, or the team too cautious. Consider shipping faster, or tightening the target.

Put the SLO, the remaining budget and the burn rate on a dashboard that product managers see as well as engineers. Its value is the shared language.

## Summary

- An SLI is good events over valid events for something users care about; an SLO is a target for it over a window; the error budget is `1 − SLO`.
- 100 percent is the wrong target: impossible, expensive, and it forbids change. Each extra nine is ten times less budget and much more engineering.
- Measure close to users, exclude client errors, express latency SLIs as "fraction under a threshold", and keep a few SLIs per service.
- Burn rate is the error ratio divided by the budget. Page at about 14.4 (2 percent of a monthly budget per hour); ticket at about 1 over days.
- Requiring both a long and a short window ignores blips, fires on real problems, and resolves quickly once they end. Guard against low traffic.
- A written budget policy turns the SLO into decisions about when to ship and when to fix.
