1. `settings=profile` samples each running thread about every 10 ms. 8 threads busy for 5 seconds would give about 4,000 samples; 480 means that, on average, only about one thread was running at a time. The others were waiting. The CPU profile is accurate, but it only describes the one thread that was working; it can't show what the waiting threads were waiting for.

2. JFR records a monitor wait only if it lasts longer than a threshold (10 ms with `profile`, 20 ms with `default`). The 29 events are the rare long waits. Most waits were shorter and weren't recorded at all. In the article's version of this experiment, lowering the threshold to 0 for a lab run turned 29 events into 66,311 waits in 5 seconds, averaging half a millisecond. The lock was the whole problem, not a minor one.

3. Confirm in a test environment with a lowered threshold:

```
-XX:StartFlightRecording:settings=profile,+jdk.JavaMonitorEnter#threshold=0ms,filename=low.jfr
```

and also take a few thread dumps under load (`jcmd <pid> Thread.print`): most request threads will show `BLOCKED (on object monitor)` at the same line.

Then look at what `EventRecorder.record` does while holding the lock. If the CPU profile's hot code (SHA-256, parsing) runs inside the `synchronized` block, move it out: compute first, lock only around the shared update, or replace the map and lock with `ConcurrentHashMap` and `LongAdder`. In the article, that change took the same workload from about 0.95 million events per second (no better than one thread) to about 7 million at 8 threads.

Verify the fix the same way you found the problem: throughput against thread count should now rise, and the sample count should approach 8 threads' worth.
