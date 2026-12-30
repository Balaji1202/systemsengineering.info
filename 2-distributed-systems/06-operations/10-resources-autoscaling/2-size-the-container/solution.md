One reasonable choice:

```yaml
resources:
  requests:
    cpu: 500m
    memory: 640Mi
  limits:
    memory: 640Mi
```

- **CPU request `500m`:** above the 0.3-core average, so the scheduler reserves what the pod typically uses plus some room, without reserving for the rare 0.9-core bursts.
- **No CPU limit:** bursts to 0.9 cores can use idle CPU on the node instead of being throttled, which would show up as latency spikes. If the cluster's policy requires one, use at least `1000m` and watch the throttling metric.
- **Memory limit `640Mi`:** the 470 MB peak plus roughly 35 percent headroom. Memory limits kill, so the headroom is cheap insurance.
- **Memory request equal to the limit:** memory isn't compressible like CPU; if the pod will use up to its limit, reserving it avoids placing the pod on a node that can't actually hold it.

With CPU request but no CPU limit, requests and limits aren't equal for every resource, so the pod is **Burstable**. (Guaranteed would need a CPU limit equal to the request.)

Heap check: 75 percent of 640 MiB is **480 MiB** of maximum heap. The measured working set of 470 MB includes everything (heap, metaspace, thread stacks, code cache, direct buffers), so the heap actually in use is well below 480 MiB; the remaining 160 MiB covers the non-heap memory. If the heap ever filled completely, heap plus non-heap could exceed 640 MiB and the container would be OOM-killed instead of getting an `OutOfMemoryError`. Watch the working set against the limit, and lower `MaxRAMPercentage` if the non-heap part turns out larger.
