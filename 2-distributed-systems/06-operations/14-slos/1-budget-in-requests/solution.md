```java
public class RequestBudget {
    public static void main(String[] args) {
        double rps = 2_000, slo = 0.999, budget = 1 - slo;
        double secondsPerMonth = 30 * 24 * 3600;

        double totalRequests = rps * secondsPerMonth;
        double allowedFailures = totalRequests * budget;
        System.out.printf("requests in 30 days : %,.0f%n", totalRequests);
        System.out.printf("allowed failures    : %,.0f%n", allowedFailures);

        double incidentFailures = rps * 25 * 60 * 0.04;
        System.out.printf("incident failures   : %,.0f = %.1f%% of the budget%n",
                incidentFailures, 100 * incidentFailures / allowedFailures);

        for (double errorRatio : new double[] {0.003, 0.02, 0.10}) {
            double burn = errorRatio / budget;
            double hoursToEmpty = 30 * 24 / burn;
            System.out.printf("error ratio %4.1f%% -> burn rate %5.1f -> budget gone in %.1f hours%n",
                    errorRatio * 100, burn, hoursToEmpty);
        }
    }
}
```

```
requests in 30 days : 5,184,000,000
allowed failures    : 5,184,000
incident failures   : 120,000 = 2.3% of the budget
error ratio  0.3% -> burn rate   3.0 -> budget gone in 240.0 hours
error ratio  2.0% -> burn rate  20.0 -> budget gone in 36.0 hours
error ratio 10.0% -> burn rate 100.0 -> budget gone in 7.2 hours
```

Five million failed requests a month sounds like a lot, until you see that a 25-minute incident at 4 percent costs 2.3 percent of it. The 2 percent case has a burn rate of 20, above the 14.4 paging threshold: it deserves a page. The 0.3 percent case doesn't page, but if it persists, the slow-burn ticket rule (burn rate above 1 over days) catches it long before the budget runs out in 10 days.
