On a run where the first execution chose to sleep, step 3 in the history is a **timer**. When the worker replays after the crash and `Math.random()` now says "don't sleep", the workflow asks for step 3 as the `create shipment` activity, finds the recorded timer value instead (a timestamp), and returns it as if it were the shipment's result. Or, the other way round, a run that first skipped the sleep finds an activity result where it expects a timer and tries to parse a shipment id as a date. Either way, the history no longer describes the code's path, and the run is corrupted, sometimes with no error.

The tiny engine doesn't notice because it looks up results by step number only. Real engines store each step's **type and name** with its result and fail the replay loudly when they don't match ("non-deterministic workflow"). A minimal version of that check here: store `name` (already in the table) and compare it on lookup.

The fix is to make the decision **once** and record it, by doing it in an activity:

```java
boolean coolingOff = Boolean.parseBoolean(
        ctx.activity("decide cooling-off", () -> String.valueOf(Math.random() < 0.5)));
if (coolingOff) ctx.sleep(Duration.ofSeconds(2));
```

The first execution records `true` or `false`; every replay reads the same answer and takes the same branch. The same goes for the current time, generated ids, and anything read from the outside world: record it, then branch on the recorded value.
