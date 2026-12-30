```java
public class CanaryGate {
    enum Decision { PROMOTE, WAIT, ROLL_BACK }

    static Decision decide(long baselineRequests, long baselineErrors,
                           long canaryRequests, long canaryErrors) {
        if (canaryRequests < 500) return Decision.WAIT;
        double baseline = (double) baselineErrors / baselineRequests;
        double canary = (double) canaryErrors / canaryRequests;
        boolean muchWorse = canary > 2 * baseline && canary - baseline > 0.001;
        return muchWorse ? Decision.ROLL_BACK : Decision.PROMOTE;
    }

    public static void main(String[] args) {
        System.out.println(decide(100_000, 300, 400, 12));     // WAIT: too few requests
        System.out.println(decide(100_000, 300, 5_000, 16));   // PROMOTE: 0.32% vs 0.30%
        System.out.println(decide(100_000, 300, 5_000, 60));   // ROLL_BACK: 1.2% vs 0.3%
        System.out.println(decide(100_000, 10, 5_000, 2));     // PROMOTE: 0.04% vs 0.01%
    }
}
```

```
WAIT
PROMOTE
ROLL_BACK
PROMOTE
```

The first case shows why the minimum matters: 12 errors in 400 requests is 3 percent, ten times the baseline, but 400 requests is too little evidence to act on in either direction. The last case shows why a relative rule alone is dangerous: 0.04 percent is four times 0.01 percent, yet the absolute difference is tiny, and rolling back for it would make every release flap.

Real canary analysis tools add more: several metrics at once (errors, latency percentiles, saturation), statistical tests instead of fixed ratios, and a rule that a few consecutive bad windows, not one, trigger the rollback.
