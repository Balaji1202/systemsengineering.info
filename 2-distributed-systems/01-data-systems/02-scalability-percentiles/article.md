# Scalability and percentiles

Google's Core Web Vitals, which grade how fast websites feel to real visitors, report the **75th percentile** of visits, not the average, because the average hides the people having a bad time. Backend performance has the same idea, in a sharper form. A page that calls many backend services is as slow as its **slowest** call, so a delay that's rare in each service becomes common for users.

This article is about describing load and performance with numbers you can reason about: load parameters, percentiles, and the tail that fan-out creates.

## Describe the load first

"We need to scale" means nothing until you say what grows. Name the **load parameters** of your system:

- requests per second, and the read-to-write ratio;
- number of active users, and how many are online at once;
- the size of the largest customer, the most items per user;
- fan-out: how many things one action touches.

Different systems are dominated by different parameters, and the dominant one shapes the design. A URL shortener is dominated by reads per second. A team chat is dominated by the largest channel. A social feed is dominated by the most-followed account.

## Describe performance as a distribution

A latency is not one number. Run the same request a thousand times and you get a thousand different times, because of garbage collection pauses, cache misses, a busy neighbor on the same host, a retransmitted packet. So describe the distribution:

- the **median** (p50): half the requests are faster than this. It's what "typical" means.
- **p95** and **p99**: 95% and 99% of requests are faster. They say how bad it is for the unlucky ones.

State them together, with the load: "p50 40 ms, p95 120 ms, p99 400 ms at 2,000 requests per second."

A percentile is easy to compute: sort the measurements and pick the value at the right rank.

```java
// Nearest-rank percentile of a sorted array.
static double percentile(double[] sorted, double p) {
    int rank = (int) Math.ceil(p / 100 * sorted.length);
    return sorted[Math.max(0, rank - 1)];
}
```

```warn header="Averages hide the tail"
A dashboard showing average latency can stay flat while 1% of users wait five seconds. And you can't average percentiles: the mean of ten servers' p99s isn't the p99 of the fleet. Collect histograms (or raw samples) and compute percentiles from the combined data. [Tail latency](info:tail-latency) goes deeper.
```

Three habits keep percentiles honest:

- **Measure where the user waits.** A server's own timer starts when it reads the request, so it misses time spent queued in front of it. Measure at the client or the load balancer too.
- **Say over what window.** "p99 over the last minute" and "p99 over the day" are different numbers. A dashboard needs both a window and a load.
- **Keep the raw data mergeable.** Export latencies as histogram buckets, which add up across servers and minutes, as you did with [RED metrics](info:observability-red). A load generator must also time each request from when it *should* have been sent, or it hides the slowness it caused ([load testing](info:load-test)).

## The tail gets worse with every call

A single backend call that's slow once in a hundred requests sounds fine. Now put twenty of those calls behind one page load, made in parallel. The page waits for the slowest. How often is at least one of them slow?

Each call avoids its p99 with probability 0.99, so all `n` calls avoid it with probability 0.99ⁿ. The chance of hitting at least one slow call is:

```
1 − 0.99ⁿ
```

For 20 calls that's 18%. Let's check with a simulation that uses realistic latencies: log-normal, median 50 ms, with a long right tail.

```java
import java.util.Arrays;
import java.util.Random;

public class TailAtScale {
    public static void main(String[] args) {
        Random rnd = new Random(3);
        int n = 200_000;

        // Latency of one backend call: log-normal, median 50 ms, long right tail.
        double[] call = new double[n];
        for (int i = 0; i < n; i++) {
            call[i] = Math.exp(Math.log(50) + 0.6 * rnd.nextGaussian());
        }
        double[] sorted = call.clone();
        Arrays.sort(sorted);
        double p99 = percentile(sorted, 99);
        System.out.printf("one call: p50 %.0f ms, p99 %.0f ms%n", percentile(sorted, 50), p99);

        for (int calls : new int[]{1, 5, 20, 50, 100}) {
            int pages = 20_000, slowPages = 0;
            double[] pageTimes = new double[pages];
            for (int p = 0; p < pages; p++) {
                double slowest = 0;
                for (int c = 0; c < calls; c++) {
                    slowest = Math.max(slowest, call[rnd.nextInt(n)]);   // a page waits for its slowest call
                }
                pageTimes[p] = slowest;
                if (slowest >= p99) slowPages++;
            }
            Arrays.sort(pageTimes);
            System.out.printf("%3d calls per page: %5.1f%% of pages wait on a p99 call (formula %5.1f%%), page p50 %3.0f ms%n",
                    calls, 100.0 * slowPages / pages, 100 * (1 - Math.pow(0.99, calls)), percentile(pageTimes, 50));
        }
    }

    // Nearest-rank percentile of a sorted array.
    static double percentile(double[] sorted, double p) {
        int rank = (int) Math.ceil(p / 100 * sorted.length);
        return sorted[Math.max(0, rank - 1)];
    }
}
```

```bash
java TailAtScale.java
```

```
one call: p50 50 ms, p99 201 ms
  1 calls per page:   1.0% of pages wait on a p99 call (formula   1.0%), page p50  50 ms
  5 calls per page:   4.9% of pages wait on a p99 call (formula   4.9%), page p50  99 ms
 20 calls per page:  18.6% of pages wait on a p99 call (formula  18.2%), page p50 149 ms
 50 calls per page:  39.6% of pages wait on a p99 call (formula  39.5%), page p50 187 ms
100 calls per page:  63.7% of pages wait on a p99 call (formula  63.4%), page p50 218 ms
```

Two things stand out:

- With 20 calls, nearly **one page load in five** hits a call from the slowest 1%. The tail of each service becomes the *common* experience of the page.
- The page's **median** climbs from 50 ms to 218 ms, even though no individual call got slower. A page's time is the maximum of its calls, and the maximum of many samples is large.

This is why teams watch the p99 and p99.9 of internal services, not just their medians, and why you'll see timeouts, hedged requests, and fewer round trips proposed again and again. Count the calls behind your busiest page, and plug the number into the formula.

## Where to put the work: fan-out on write or on read

Load parameters also decide *where* work happens. Take a social feed: a user posts, and their followers should see it.

**Fan-out on read.** Store each post once, under its author. When someone opens their feed, fetch recent posts from everyone they follow and merge them. Writes are cheap: one row. Reads are expensive, and grow with how many accounts the reader follows.

**Fan-out on write.** When someone posts, push the post's id into a precomputed feed for each follower. Reading a feed is cheap: one list. Writing is expensive, and grows with the author's follower count. An account with ten million followers causes ten million writes for one post.

Neither is right on its own. Real systems use a **hybrid**: fan-out on write for ordinary accounts, and fan-out on read for the few huge accounts, whose posts are merged in when a feed is read. The general lesson: **find the load parameter that dominates, and decide whether to pay at write time or at read time.** [Designing a news feed](info:news-feed) works through the full design.

## Scaling up and scaling out

- **Scaling up** (vertical): a bigger machine. Simple, and it goes surprisingly far: a single modern server with many cores and a few hundred gigabytes of memory runs a lot of businesses. But it has a ceiling, and it's still one machine.
- **Scaling out** (horizontal): more machines. The system has to be designed for it (stateless services, partitioned data), and it brings every distributed-systems problem in the rest of this part.

Good designs usually scale up first, because it costs nothing in complexity, and scale out when the numbers say they must. Don't distribute a system that fits on one machine.

## What goes wrong in real systems

- **Averages on dashboards,** hiding the tail users feel.
- **Optimizing the wrong load parameter:** a design that handles 10,000 reads per second beautifully and falls over for the one customer with 50,000 items.
- **Ignoring fan-out:** "just one more call" added to every page load.
- **Testing with uniform data.** Real data is skewed: one huge customer, a few viral items.
- **Premature distribution:** paying for scale you don't have.

## Summary

- Name the load parameters (requests per second, read/write ratio, largest customer, fan-out) and find the one that dominates.
- Report latency as percentiles at a stated load: p50 for typical, p95/p99 for the unlucky. Don't average percentiles.
- A page that makes `n` parallel calls waits for the slowest; the chance of hitting a p99 call is 1 − 0.99ⁿ, 18% for 20 calls. Fan-out turns rare slowness into common slowness.
- Fan-out on write makes reads cheap and writes expensive; fan-out on read is the opposite. Hybrids handle skew.
- Scale up first; scale out when you must.
