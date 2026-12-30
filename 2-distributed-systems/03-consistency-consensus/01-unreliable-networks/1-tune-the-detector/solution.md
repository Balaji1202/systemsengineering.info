For the first experiment change one constant:

```java
if (random.nextDouble() < 0.02) {                                 // 2% of messages stall
```

A typical run:

```
timeout  150 ms: 925 false alarms per hour, a real crash noticed after ~150 ms
timeout  250 ms: 680 false alarms per hour, a real crash noticed after ~250 ms
timeout  500 ms: 473 false alarms per hour, a real crash noticed after ~500 ms
timeout 1000 ms: 252 false alarms per hour, a real crash noticed after ~1000 ms
timeout 3000 ms:   0 false alarms per hour, a real crash noticed after ~3000 ms
```

Every timeout shorter than the longest stall gets roughly ten times more false alarms. Only a timeout longer than the 2-second stalls stays quiet.

For the second experiment, put the stall rate back and use `Math.log(20)`:

```
timeout  150 ms: 5582 false alarms per hour, ...
timeout  250 ms:  526 false alarms per hour, ...
timeout  500 ms:   61 false alarms per hour, ...
timeout 1000 ms:   35 false alarms per hour, ...
timeout 3000 ms:    0 false alarms per hour, ...
```

The short timeouts explode: with a 20 ms median and a long log-normal tail, a 50 ms allowance (150 ms minus the 100 ms interval) is now inside the ordinary distribution, and even 150 ms is often exceeded. From 500 ms up, barely anything changes, because those false alarms come from the stalls, not from ordinary delays.

So the **tail** decides. The typical delay sets a floor you can't go below, but above that floor, the false-alarm rate is driven by how often and how long the rare stalls are. That's why you measure p99 and p99.9 latency before choosing a timeout, and why adaptive detectors track the spread of delays rather than the average.
