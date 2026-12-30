deep: true

---

# Resources, limits and autoscaling

This is a deep dive: it builds on the resource settings in [Kubernetes](info:kubernetes) and the kernel mechanisms in [cgroups](info:cgroups), and adds scheduling, eviction and autoscaling. You can skip it and continue with [Probes and zero-downtime rollouts](info:probes-rollouts).

Ten pods land on a node with 8 GB of memory. If each one may grow without bound, the first that leaks takes the other nine down with it, and the scheduler has no idea how many pods a node can hold. So every container declares what it expects to use and the most it may use, and Kubernetes uses those numbers for two jobs: **placing** pods on nodes, and **protecting** pods from each other.

## Requests and limits

For each container, and for each resource (CPU and memory), you can set:

- A **request**: what the container needs. The **scheduler** places a pod only on a node whose free capacity covers its requests. Free capacity means the node's allocatable resources minus the *requests* of pods already there, not their actual usage. The CPU request also becomes the container's relative CPU weight (`cpu.weight` in its cgroup) when the node is busy.
- A **limit**: the most it may use. It becomes the cgroup limit. Over the **memory** limit, the container is OOM-killed (exit code 137). Over the **CPU** limit, it's throttled.

```yaml
resources:
  requests:
    cpu: 250m
    memory: 384Mi
  limits:
    memory: 512Mi
```

`250m` is 250 millicores: a quarter of one CPU core. `384Mi` is 384 mebibytes (Kubernetes uses `Mi` and `Gi` for powers of two, `M` and `G` for powers of ten). This example sets no CPU limit on purpose; more on that below.

Requests matter more than people expect. Set them too **high**, and you pay for capacity nobody uses: the scheduler reserves it, so fewer pods fit on each node. Set them too **low**, and nodes become **overcommitted**: the scheduler packs pods onto a node whose real usage is already high, they compete for CPU, and when memory runs out, some get evicted. Requests should reflect measured, typical usage under load; limits, a safe maximum.

## Quality of service classes

When a node runs short of memory, the kubelet evicts pods to protect the node. The order depends on each pod's **quality of service class**, which Kubernetes derives from its requests and limits:

- **Guaranteed**: every container has requests equal to limits, for both CPU and memory. Evicted last.
- **Burstable**: at least one request or limit is set, but not equal everywhere. In between.
- **BestEffort**: no requests or limits at all. Evicted first.

The example above is Burstable. Anything important shouldn't be BestEffort.

## Memory limits kill, CPU limits slow

[cgroups](info:cgroups) showed both effects on a real kernel. In Kubernetes terms:

- **Set a memory limit, always**, with headroom above the observed peak. Without one, a leak can push the whole node into memory pressure and take neighbors down with it. For a JVM, make sure the heap leaves room for the JVM's other memory: with a 512 MB limit, `-XX:MaxRAMPercentage=75` gives a heap of about 384 MB, and thread stacks, metaspace and the code cache share the rest ([Containerize the service](info:containerize) shows how to measure). A limit that's too tight shows up as restarts that look random, with `Reason: OOMKilled` in `kubectl describe pod`.
- **CPU limits are debated.** A limit causes throttling whenever the container uses its quota within a period, which adds latency even when average usage is low. Many teams set a CPU **request** but **no CPU limit**: the pod may use idle CPU on the node, and the request still guarantees its share under contention. Others keep limits for predictability, or because their clusters are shared between teams. Decide with data: measure throttling (the `container_cpu_cfs_throttled_periods_total` metric, shown in [Kubernetes observability](info:k8s-observability)) before and after.

```warn header="The JVM sizes itself from the CPU limit"
A JVM computes its "available processors" from the CPU limit (rounded up), and sizes its garbage collector threads, its JIT compiler threads and the common `ForkJoinPool` from that number. A pod with a `500m` limit gets a JVM that believes it has one CPU. Without a CPU limit, the JVM sees all the node's cores, which may be more threads than you want; `-XX:ActiveProcessorCount=N` sets the number explicitly.
```

## The Horizontal Pod Autoscaler

The **Horizontal Pod Autoscaler** (HPA) is another control loop. It reads a metric, compares it with a target, and changes the Deployment's replica count. The core formula:

```text
desiredReplicas = ceil( currentReplicas × currentMetric / targetMetric )
```

With a small tolerance: if the ratio is within 10 percent of 1, the HPA does nothing, which avoids constant small adjustments. Here it is in Java, clamped to a minimum and maximum:

```java
public class HpaMath {
    static final double TOLERANCE = 0.10;      // the HPA ignores changes within 10% of the target

    static int desiredReplicas(int current, double metric, double target, int min, int max) {
        double ratio = metric / target;
        if (Math.abs(ratio - 1.0) <= TOLERANCE) return current;   // close enough: do nothing
        int desired = (int) Math.ceil(current * ratio);
        return Math.clamp(desired, min, max);
    }

    public static void main(String[] args) {
        int min = 2, max = 20;
        double target = 60;                       // average CPU utilization, percent of requests
        int[][] cases = {{4, 90}, {6, 20}, {5, 64}, {3, 100}, {8, 15}, {10, 400}};
        for (int[] c : cases) {
            System.out.printf("%2d replicas at %3d%% -> %2d replicas%n",
                    c[0], c[1], desiredReplicas(c[0], c[1], target, min, max));
        }
    }
}
```

```
 4 replicas at  90% ->  6 replicas
 6 replicas at  20% ->  2 replicas
 5 replicas at  64% ->  5 replicas
 3 replicas at 100% ->  5 replicas
 8 replicas at  15% ->  2 replicas
10 replicas at 400% -> 20 replicas
```

At 64 percent against a target of 60, the ratio is 1.07, inside the tolerance, so nothing changes. At 400 percent the formula asks for 67 replicas and the maximum caps it at 20.

The manifest, using the `autoscaling/v2` API:

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: orders
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: orders
  minReplicas: 2
  maxReplicas: 20
  metrics:
    - type: Resource
      resource:
        name: cpu
        target:
          type: Utilization
          averageUtilization: 60
  behavior:
    scaleDown:
      stabilizationWindowSeconds: 300
```

Things to know before trusting it:

- **Utilization is measured against requests.** "60 percent" means 60 percent of the requested `250m`, not of a core. Unrealistic requests give unrealistic scaling. It also needs the metrics server installed in the cluster.
- **Scaling up is fast and scaling down is slow on purpose.** By default, the HPA uses the highest recommendation of the last five minutes when scaling down (the stabilization window above), so a brief dip doesn't remove pods that are needed a minute later.
- **Remove `replicas` from the Deployment manifest** once an HPA manages it, or every `kubectl apply` resets the count the HPA chose.
- **New pods take time to help.** A JVM pod may need 30 seconds or more to start and warm up. An autoscaler handles gradual growth; it won't save you from a spike that arrives faster than pods start. Keep headroom: a target of 60 percent, not 90.

## Pick the right signal

CPU is a good signal for services whose work is CPU-bound. For many backend services it isn't.

A **queue worker** that spends its time waiting for the database or an external API uses little CPU, even while its backlog grows by thousands of jobs. CPU-based scaling never fires. The signal that reflects unmet demand is the **queue itself**: the number of ready jobs, or better, the age of the oldest ready job. The HPA can scale on such metrics through the custom and external metrics APIs, usually supplied by an adapter for Prometheus, or by **KEDA**, a widely used add-on that scales Deployments on queue lengths, Kafka consumer lag, database query results and many other sources.

For example, scaling Kafka consumers on lag ([Consumer groups](info:consumer-groups)) with a KEDA `ScaledObject` looks like this:

```yaml
apiVersion: keda.sh/v1alpha1
kind: ScaledObject
metadata:
  name: orders-worker
spec:
  scaleTargetRef:
    name: orders-worker
  minReplicaCount: 2
  maxReplicaCount: 12            # no more than the topic's partitions
  triggers:
    - type: kafka
      metadata:
        bootstrapServers: kafka:9092
        consumerGroup: orders-worker
        topic: orders
        lagThreshold: "500"      # aim for about 500 messages of lag per replica
```

The maximum here comes from the dependency: a consumer group can't use more consumers than the topic has partitions. That's the general rule.

```warn header="Scaling out can make things worse"
More pods help only if the pods are the bottleneck. If the database is, each new pod adds another connection pool (10 pods with 20 connections each is 200 connections), and the database slows down further. Find the actual constraint first ([Connection pooling](info:connection-pooling) and [Capacity planning](info:capacity-planning)), and cap `maxReplicas` at what the dependencies can bear.
```

## When the cluster is full

The HPA creates pods; it doesn't create nodes. Pods that don't fit anywhere stay `Pending`. A **cluster autoscaler** (or Karpenter, on AWS and some other clouds) watches for pending pods and adds nodes, and removes nodes that sit mostly empty. Adding a node takes minutes, not seconds, which is one more reason to keep headroom.

Removing nodes, like upgrading them, drains their pods. A **PodDisruptionBudget** ([Probes and zero-downtime rollouts](info:probes-rollouts)) keeps those drains from taking too many replicas of one service at once.

## Summary

- Requests drive scheduling and CPU weight; limits become cgroup limits. Set requests from measured typical usage and memory limits from the measured peak plus headroom.
- Pods are Guaranteed, Burstable or BestEffort, which decides the eviction order under memory pressure.
- Always set a memory limit and leave room outside the JVM heap. CPU limits cause throttling; measure before deciding, and remember the JVM sizes itself from them.
- The HPA computes `ceil(current × metric / target)`, ignores changes within 10 percent, scales up quickly and down slowly. Utilization is relative to requests.
- Scale on the signal that reflects demand: queue age or consumer lag for workers, not CPU. KEDA makes that easy.
- Cap scaling at what dependencies can bear, and keep headroom for pod startup and node provisioning.
