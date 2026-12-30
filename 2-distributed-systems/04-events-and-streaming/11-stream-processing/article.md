deep: true

---

# Stream processing: event time, windows and watermarks

This is a deep dive: it builds on [consumer groups](info:consumer-groups) and [delivery semantics](info:delivery-semantics) to compute results over a stream as it flows. You can skip it, and the aggregation build after it, and continue with [Shipping behind a flag](info:ship-behind-a-flag).

Think of a live dashboard in a web app: "orders per minute". Now picture a customer who places an order on a train with no signal; the app delivers it two minutes later. Which minute does it count in: the one when it **happened**, or the one when it **arrived**? That choice, event time versus processing time, is the first idea in stream processing, and getting it wrong produces numbers that are wrong without any error.

## Two clocks

- **Event time**: when the event actually happened, the `occurred_at` inside the event ([Event schemas](info:event-schemas)).
- **Processing time**: when your consumer happens to handle it.

Events arrive **late and out of order**. Phones go offline, retries add delay, one partition lags behind the others, a consumer is down for ten minutes and then catches up. If you aggregate by processing time, your results depend on delays and outages, not on what happened. ([Clocks](info:clocks) covers the other caveat: event time comes from some machine's clock, which can be wrong.)

## The effect, simulated

The program below generates 20,000 events spread evenly over 10 minutes of event time. Most (90 percent) arrive a couple of seconds after they happen, 8 percent arrive 20 to 90 seconds late, and 2 percent up to five minutes late. It counts events per minute two ways: by event time (the truth) and by arrival time.

```java
import java.util.*;

public class LateEvents {
    record Event(double eventTime, double arrivalTime) {}

    public static void main(String[] args) {
        var random = new Random(8);
        var events = new ArrayList<Event>();
        for (int i = 0; i < 20_000; i++) {
            double et = random.nextDouble() * 600;                      // 10 minutes of event time
            double r = random.nextDouble();
            double delay = r < 0.90 ? -2 * Math.log(1 - random.nextDouble())   // most: about 2 s
                         : r < 0.98 ? 20 + random.nextDouble() * 70             // 8%: 20 to 90 s late
                         : 90 + random.nextDouble() * 210;                      // 2%: up to 5 min late
            events.add(new Event(et, et + delay));
        }

        int[] truth = new int[20], byArrival = new int[20];
        for (var e : events) {
            truth[(int) (e.eventTime() / 60)]++;
            byArrival[(int) (e.arrivalTime() / 60)]++;
        }
        System.out.println("minute | true (event time) | by arrival time | error");
        for (int m = 0; m < 4; m++) {
            System.out.printf("%6d | %17d | %15d | %+5.1f%%%n",
                    m, truth[m], byArrival[m], 100.0 * (byArrival[m] - truth[m]) / truth[m]);
        }

        // Process in arrival order; a window closes once the watermark passes its end.
        events.sort(Comparator.comparingDouble(Event::arrivalTime));
        System.out.println("\nallowed lateness | dropped as late | minute 1 vs true");
        for (int allowed : new int[]{0, 5, 30, 120, 300}) {
            int[] counted = new int[20];
            int dropped = 0;
            double watermark = Double.NEGATIVE_INFINITY;
            for (var e : events) {
                watermark = Math.max(watermark, e.eventTime() - allowed);   // newest event time seen, minus the allowance
                int w = (int) (e.eventTime() / 60);
                if ((w + 1) * 60 <= watermark) dropped++;     // its window already closed
                else counted[w]++;
            }
            System.out.printf("%14d s | %6d (%4.1f%%)  | %d vs %d (%+.1f%%)%n", allowed, dropped,
                    100.0 * dropped / events.size(), counted[1], truth[1],
                    100.0 * (counted[1] - truth[1]) / truth[1]);
        }
    }
}
```

The first half of the output:

```
minute | true (event time) | by arrival time | error
     0 |              2053 |            1844 | -10.2%
     1 |              1969 |            1870 |  -5.0%
     2 |              2020 |            2023 |  +0.1%
     3 |              2077 |            2006 |  -3.4%
```

Minute 0 is 10 percent short, because its late events were counted in later minutes. Later minutes look closer to the truth only because they receive late events from earlier minutes in exchange for their own: two errors cancelling, not accuracy. The error is **systematic**, not noise, and it gets much worse during an outage, when everything arrives late at once.

## Windows

A **window** groups events for an aggregate:

- **Tumbling**: fixed size, no overlap. "Orders per minute."
- **Hopping** (often called sliding): fixed size, overlapping, advancing by a smaller step. "Orders in the last 5 minutes, updated every minute."
- **Session**: per key, a burst of activity that ends after a gap of inactivity. "A user's visit, ending after 30 minutes idle."

## Watermarks: when is a window done?

If events can be arbitrarily late, no window can ever be sure it has everything. A **watermark** is the processor's running estimate of progress in event time: "I don't expect any more events older than T." A window closes, and its result is final, when the watermark passes the window's end. A common heuristic is the one in the program: **watermark = newest event time seen − allowed lateness**.

The trade-off is the same one as in failure detection ([Unreliable networks](info:unreliable-networks)): wait longer for completeness, or answer sooner and be less accurate. The second half of the output measures it for this stream:

```
allowed lateness | dropped as late | minute 1 vs true
             0 s |   2015 (10.1%)  | 1718 vs 1969 (-12.7%)
             5 s |   1483 ( 7.4%)  | 1780 vs 1969 (-9.6%)
            30 s |    937 ( 4.7%)  | 1848 vs 1969 (-6.1%)
           120 s |    187 ( 0.9%)  | 1941 vs 1969 (-1.4%)
           300 s |      0 ( 0.0%)  | 1969 vs 1969 (+0.0%)
```

With no allowance, a tenth of all events miss their window. Waiting two minutes cuts the error for minute 1 to 1.4 percent; waiting five minutes gives the exact answer, five minutes late. These numbers belong to the delay distribution we invented. Your stream's lateness profile decides the right setting, so measure it: record `processing time − event time` for real events and look at the percentiles.

## What to do with late events

Decide per use case:

1. **Drop** them, and **count** what you drop. A dropped-event counter turns silent inaccuracy into a measured, alertable number.
2. **Send them to a side output**, a "late" topic, for a separate correction job.
3. **Update and re-emit** the window's result. Downstream systems must then accept corrections: an upsert keyed by `(window, key)`, not an append.
4. **Wait longer**, at the cost of latency.

Many dashboards do the third: show the best current estimate and let it settle over a few minutes.

## State and fault tolerance

A stream processor keeps **state**: counts per window and key, a session's events so far. That state must survive a crash **consistently with the input position**, or a restart double counts or loses events. It's the same problem as committing offsets in [Delivery semantics](info:delivery-semantics), with more state.

Frameworks solve it for you. Kafka Streams keeps state in local stores backed by changelog topics and uses [Kafka transactions](info:idempotent-producers) to commit state, output and input offsets together. Apache Flink takes periodic checkpoints of all state plus input offsets. A simple consumer can do it too, by writing finished results and its offset in one database transaction, which is exactly what [the next article](info:streaming-aggregation) builds.

## Practical points

- **Key by what you aggregate on**, so each key's events reach one consumer ([Partitions and keys](info:partitions-keys)).
- **The watermark is held back by the slowest partition.** A processor reading several partitions must use the minimum of their watermarks, or it closes windows while a lagging partition still has their events. So a hot key or a lagging partition delays every window.
- **Idle partitions stall watermarks.** A partition that receives nothing never advances its watermark, so nothing closes. Processors mark a partition idle after a timeout and leave it out of the minimum.
- **State size.** Unbounded keys mean unbounded memory; expire state for windows that have closed.
- **Reprocessing is a superpower.** Fix a bug, reset the group's offsets, recompute. The log kept the input.

## What goes wrong

- **Aggregating by processing time** and trusting the numbers.
- **A watermark too aggressive**, silently dropping late events nobody counts.
- **A watermark too conservative**, so results arrive late and dashboards look dead.
- **Downstream systems that can't accept corrections** to windows already emitted.
- **State that isn't saved with the input position**, so restarts double count.
- **One idle partition** blocking every window.

## Summary

- Event time is when it happened; processing time is when you saw it. Aggregate by event time.
- Late, out-of-order events bias processing-time results systematically; in our simulation minute 0 was 10 percent short.
- Windows group events: tumbling, hopping or session.
- A watermark estimates event-time progress and decides when a window closes; allowed lateness trades latency for accuracy.
- Count, divert or correct late events; never drop them silently.
- State and input offsets must be saved together; the slowest or idle partition holds back the watermark.
