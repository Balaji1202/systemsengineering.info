The CPU *is* the problem; the average hides it.

A throttling ratio of 0.38 means that in 38% of the 100 ms scheduling periods, the container used its whole quota (100 ms of CPU time at a limit of 1) and then had to wait for the next period. Average usage of 0.45 cores is measured over seconds, so bursts that hit the limit and then stall average out to a comfortable-looking number. Requests that arrive during a stall wait up to the rest of the period, and several stalls in a row add up, which is exactly what p99 sees. The new export endpoint is the likely source of the bursts: serializing a large response is CPU-heavy, and it delays every other request on that pod, which is why *all* routes got slower.

To confirm:

- Plot the throttling ratio and p99 together over time. They should rise together at the release.
- Check whether latency correlates with export requests: p99 per pod against export requests per pod.
- Rule out the database: if database query latency (from the connection pool or traces) is unchanged, it isn't the database. Traces of slow requests should show time spent in the service itself, not in the database span.

Fixes, roughly in order of preference:

1. **Make the export cheaper or move it**: stream the response instead of building it in memory, paginate it, or run it as a background job (see [Background jobs](info:workers-leases)) so it doesn't share CPU with latency-sensitive requests.
2. **Raise or remove the CPU limit**: keep `requests.cpu` as the scheduling guarantee and raise `limits.cpu` (or remove it, if the cluster's policy allows) so bursts can use idle CPU on the node. [Resources and autoscaling](info:resources-autoscaling) discusses the tradeoff.
3. **Scale out**: more pods spread the export bursts thinner. It works but costs more, and it treats the symptom.

Also check the JVM: with a limit of 1 the JVM sees one CPU and picks the serial collector, so GC pauses run on that single CPU too. If you raise the limit to 2 or more and the container has at least about 1.8 GB of memory, the JVM picks G1 instead.
