1. With the live set at about 400 MB of a 1 GB heap, the old generation sits below 80%, so G1 should stop starting new marking cycles once the live set is built. Less concurrent work means less GC CPU and more throughput, close to the doubled-heap result.

2. A typical run with the article's setup (2-CPU container, `-Xmx1g`, 400 MB live):

```
G1 default:       653 req/s   GC share 18%   20 marking cycles
G1 IHOP 80%:      841 req/s   GC share <1%   2 marking cycles (during startup)
G1 with -Xmx2g:   971 req/s   GC share <1%   2 marking cycles
```

The prediction held. Throughput went from 653 to 841 requests per second without a byte more memory. (The doubled heap was still faster: with a larger young generation, young collections were less frequent.)

3. Marking takes time, and while it runs, the application keeps promoting objects into the old generation. G1 starts marking early precisely so that it finishes before the heap fills. With a high threshold, if the live set grows (a cache warms up, a traffic spike creates many sessions), marking may start too late, the heap runs out before it finishes, and G1 falls back to a **full collection**: a long stop-the-world pause over the whole heap. The adaptive threshold exists to prevent exactly that.

How to notice: watch the GC log or JFR for `Pause Full` and "to-space exhausted" / evacuation failure events, and for pauses lining up with latency spikes. Any full collection under normal load means the threshold is too high for the workload.

The setting is a reasonable fix for a service with a large, stable live set and a fixed container size. For most services, giving the collector more memory is the safer trade.
