A run is green only if every test passes, so the probability is (1 − *p*)^400.

```java
public class GreenRuns {
    public static void main(String[] args) {
        int tests = 400;
        for (double p : new double[] {0.001, 0.005, 0.01}) {
            System.out.printf("p = %.1f%%  ->  green %.1f%% of runs%n", p * 100, Math.pow(1 - p, tests) * 100);
        }
        double maxP = 1 - Math.pow(0.95, 1.0 / tests);
        System.out.printf("for 95%% green runs, p <= %.4f%%%n", maxP * 100);
    }
}
```

```
p = 0.1%  ->  green 67.0% of runs
p = 0.5%  ->  green 13.5% of runs
p = 1.0%  ->  green 1.8% of runs
for 95% green runs, p <= 0.0128%
```

Even at one spurious failure per thousand runs per test, a third of all runs are red for no reason. To keep 95 percent of runs green, each test may fail spuriously only about once in 7,800 runs. That's why flakiness can't be tolerated test by test: it compounds across the suite.
