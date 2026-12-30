Replace the delay and the list of allowances:

```java
double delay = r < 0.99 ? -2 * Math.log(1 - random.nextDouble())   // 99%: about 2 s
             : 20 + random.nextDouble() * 280;                      // 1%: 20 s to 5 min late
```

```java
for (int allowed : new int[]{0, 5, 10, 20, 30, 60, 120}) {
```

```
allowed lateness | dropped as late | minute 1 vs true
             0 s |    715 ( 3.6%)  | 1890 vs 1969 (-4.0%)
             5 s |    196 ( 1.0%)  | 1950 vs 1969 (-1.0%)
            10 s |    156 ( 0.8%)  | 1953 vs 1969 (-0.8%)
            20 s |    149 ( 0.7%)  | 1954 vs 1969 (-0.8%)
            30 s |    145 ( 0.7%)  | 1955 vs 1969 (-0.7%)
            60 s |    106 ( 0.5%)  | 1959 vs 1969 (-0.5%)
           120 s |     70 ( 0.4%)  | 1962 vs 1969 (-0.4%)
```

**About 5 seconds** gets the error to 1 percent: it covers almost all of the "normal" 2-second delays. After that the curve is nearly flat. The remaining error comes from the 1 percent of very late events, spread over five minutes, so each extra minute of waiting recovers only a fraction of a percent while delaying **every** result by that minute.

That's the general shape: a lateness profile has a body and a tail. Set the allowed lateness to cover the body, and handle the tail another way: count it, send it to a side output, or emit corrections later.
