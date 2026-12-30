```java
import java.util.Arrays;
import java.util.Random;
import java.util.stream.DoubleStream;

public class MergeP99 {
    public static void main(String[] args) {
        var rnd = new Random(3);
        double[] a = rnd.doubles(9_000).map(x -> 5 + x * 10).toArray();     // host A
        double[] b = rnd.doubles(1_000).map(x -> 150 + x * 100).toArray();  // host B
        double p99a = p99(a), p99b = p99(b);
        double merged = p99(DoubleStream.concat(Arrays.stream(a), Arrays.stream(b)).toArray());
        System.out.printf("p99 host A %.1f ms, host B %.1f ms%n", p99a, p99b);
        System.out.printf("average of the p99s %.1f ms%n", (p99a + p99b) / 2);
        System.out.printf("p99 of all requests %.1f ms%n", merged);
    }

    static double p99(double[] values) {
        double[] s = values.clone();
        Arrays.sort(s);
        return s[(int) Math.ceil(0.99 * s.length) - 1];
    }
}
```

```
p99 host A 14.9 ms, host B 248.7 ms
average of the p99s 131.8 ms
p99 of all requests 241.5 ms
```

The dashboard says 132 ms. The real p99 is 242 ms, almost twice as much. A simple average gives each host the same weight even though host B served only a tenth of the traffic, and, more fundamentally, a percentile of combined data can't be computed from the percentiles of the parts at all. The average could just as well come out too high with other data.

Monitoring systems solve this by storing **histograms** (counts per latency bucket), which can be added across hosts and time windows; the percentile is computed from the merged histogram.
