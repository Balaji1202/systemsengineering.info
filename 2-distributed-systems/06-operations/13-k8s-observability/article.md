deep: true

---

# Observability on Kubernetes

This is a deep dive: it takes the metrics, logs, and traces from [Metrics, traces and the RED method](info:observability-red) and shows what changes when the service runs on [Kubernetes](info:kubernetes), where pods come and go and the platform itself becomes a source of failures. You can skip it and continue with [SLOs and error budgets](info:slos).

On a single VM, observability is simple to wire up. The log file is at a known path, Prometheus scrapes a fixed address, and when the process crashes, the machine and its files are still there. Kubernetes takes all three away. Pods get new names and IP addresses on every rollout. A crashed container's filesystem is gone. And a new class of failures appears that the application can't see from inside: the pod was OOM-killed, the node evicted it, the scheduler couldn't place it, the CPU limit throttled it.

So observability on Kubernetes has two jobs. Keep the application's own signals (RED metrics, logs, traces) working even though targets move. And add the platform's signals, so that when a request is slow you can tell "the code is slow" from "the container is starved".

## Logs: write to stdout, let the node ship them

The rule is short: the application writes one log event per line to standard output, and nothing else. No log files, no rotation, no shipping from inside the app.

The container runtime captures stdout and stderr and the kubelet stores them on the node under `/var/log/pods/<namespace>_<pod>_<uid>/<container>/`. That's what `kubectl logs` reads. Those files are rotated by size and deleted when the pod is removed, so they're a buffer, not storage. A log agent runs on every node as a DaemonSet (Fluent Bit, Vector, or the OpenTelemetry Collector), tails those files, attaches the pod's namespace, name, and labels from the Kubernetes API, and ships the events to a store such as Loki or Elasticsearch.

This split is what makes logs survive pod deletion, and it's also why the app shouldn't format logs for humans. A multi-line stack trace becomes several separate events once a line-oriented agent reads it. One JSON object per line avoids that:

```java
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;

public class JsonLog {
    static void log(String level, String msg, Map<String, Object> fields) {
        var sb = new StringBuilder("{\"ts\":\"").append(Instant.now())
            .append("\",\"level\":\"").append(level)
            .append("\",\"msg\":").append(quote(msg));
        fields.forEach((k, v) -> sb.append(',').append(quote(k)).append(':')
            .append(v instanceof Number ? v.toString() : quote(String.valueOf(v))));
        System.out.println(sb.append('}'));
    }

    static String quote(String s) {
        var sb = new StringBuilder("\"");
        for (char c : s.toCharArray()) {
            switch (c) {
                case '"' -> sb.append("\\\"");
                case '\\' -> sb.append("\\\\");
                case '\n' -> sb.append("\\n");
                case '\t' -> sb.append("\\t");
                default -> {
                    if (c < 0x20) sb.append(String.format("\\u%04x", (int) c));
                    else sb.append(c);
                }
            }
        }
        return sb.append('"').toString();
    }

    public static void main(String[] args) {
        var f = new LinkedHashMap<String, Object>();
        f.put("trace_id", "4bf92f3577b34da6a3ce929d0e0e4736");
        f.put("order_id", 1042);
        f.put("duration_ms", 87);
        log("INFO", "order created", f);

        var e = new LinkedHashMap<String, Object>();
        e.put("trace_id", "0af7651916cd43dd8448eb211c80319c");
        e.put("error", "java.sql.SQLTransientConnectionException: pool timeout\n\tat com.zaxxer...");
        log("ERROR", "order failed", e);
    }
}
```

```
$ java JsonLog.java
{"ts":"2026-12-30T04:53:29.976543Z","level":"INFO","msg":"order created","trace_id":"4bf92f3577b34da6a3ce929d0e0e4736","order_id":1042,"duration_ms":87}
{"ts":"2026-12-30T04:53:29.977692Z","level":"ERROR","msg":"order failed","trace_id":"0af7651916cd43dd8448eb211c80319c","error":"java.sql.SQLTransientConnectionException: pool timeout\n\tat com.zaxxer..."}
```

The stack trace's newlines are escaped, so the error stays one event. In a real service you'd use a JSON encoder for Logback or Log4j rather than hand-rolling one; Spring Boot has structured logging built in (see [Configuration and secrets in production](https://balaji1202.github.io/java.info/prod-config.html) for the profile setup and [tracing](https://balaji1202.github.io/java.info/tracing.html) for putting the trace id into every line). The point of the sketch is the contract: one line, valid JSON, a trace id, and fields you can filter on.

```smart header="kubectl logs --previous"
When a container crashes and restarts, `kubectl logs` shows the *new* container, which has barely started. The lines that explain the crash belong to the previous one: `kubectl logs <pod> --previous`. The kubelet keeps only that one previous container's log, so on a crash loop, read it quickly or rely on the shipped copy.
```

Two things don't reach the logs at all. An OOM kill sends `SIGKILL`, so the JVM writes nothing; the evidence is in the pod status (`Last State: Terminated, Reason: OOMKilled, Exit Code: 137`). And scheduling failures, failed probes, and evictions are **Events**, a separate Kubernetes object that expires after about an hour by default. `kubectl get events --sort-by=.lastTimestamp` is the first command for "something happened to my pods", and a small exporter that ships Events into the log store is worth installing so they outlive that hour.

## Metrics: three sources

A Kubernetes cluster has three kinds of metrics, from three places:

| Source | Answers | Examples |
|---|---|---|
| The application's `/metrics` | Is the service doing its job? | `http_requests_total`, `http_request_duration_seconds_bucket` |
| **kube-state-metrics** | What state are the Kubernetes objects in? | restarts, readiness, desired vs available replicas, resource requests and limits |
| **cAdvisor** (inside the kubelet) and node-exporter | What are containers and nodes actually using? | memory working set, CPU time, CPU throttling, disk, network |

kube-state-metrics reads the API server and turns object status into metrics; it says nothing about usage. cAdvisor reads the [cgroup](info:cgroups) files of each container, the same `memory.current` and `cpu.stat` you read by hand, and exposes them through the kubelet. Most clusters install all of this with the **kube-prometheus-stack** Helm chart, which bundles the Prometheus Operator, Prometheus, Alertmanager, Grafana, kube-state-metrics, and node-exporter.

### Finding the pods to scrape

Pod IPs change on every rollout, so you can't list scrape targets by address. Prometheus discovers them from the Kubernetes API instead, and with the Prometheus Operator you declare what to scrape with a **ServiceMonitor**:

```yaml
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: orders
  labels:
    release: kube-prometheus-stack
spec:
  selector:
    matchLabels:
      app: orders
  endpoints:
    - port: http
      path: /metrics
      interval: 15s
```

This says: find Services labeled `app: orders`, look up their endpoints, and scrape each ready pod behind the port *named* `http`. Two details trip people up. The Service port must have a name (`name: http` in its `ports` entry), because the ServiceMonitor refers to it by name. And the `release` label must match what the Prometheus instance selects on; with kube-prometheus-stack the default is the Helm release name. A ServiceMonitor that matches nothing produces no error, only an absent target, so check the Prometheus targets page after applying one.

Prometheus attaches `namespace`, `pod`, and `service` labels to every scraped series. That's useful (you can compare pods) and also a hazard, covered below.

## Queries for the platform's failures

The RED queries from [Metrics, traces and the RED method](info:observability-red) stay the same; sum them across pods. These are the platform queries to add. cAdvisor series include one for the pod-level cgroup with an empty `container` label, so filter it out with `container!=""`.

```
# Restarts in the last hour, per pod
increase(kube_pod_container_status_restarts_total{namespace="orders"}[1h])

# Why did it last restart? (OOMKilled, Error, ...)
kube_pod_container_status_last_terminated_reason{namespace="orders"}

# Pods that are running but not ready
sum by (pod) (kube_pod_status_ready{namespace="orders", condition="false"})

# Replicas wanted vs replicas available
kube_deployment_spec_replicas{deployment="orders"}
  - kube_deployment_status_replicas_available{deployment="orders"}

# Memory: working set as a fraction of the limit
max by (pod) (container_memory_working_set_bytes{namespace="orders", container="orders"})
  / max by (pod) (kube_pod_container_resource_limits{namespace="orders", container="orders", resource="memory"})

# CPU throttling: fraction of scheduling periods in which the container was throttled
sum by (pod) (rate(container_cpu_cfs_throttled_periods_total{namespace="orders", container!=""}[5m]))
  / sum by (pod) (rate(container_cpu_cfs_periods_total{namespace="orders", container!=""}[5m]))
```

Each one maps to a failure from earlier articles. Restarts with reason `OOMKilled` are the exit 137 from [cgroups](info:cgroups). Not-ready pods are failing readiness, as in [Probes and zero-downtime rollouts](info:probes-rollouts). A replica gap that doesn't close is a stalled rollout or an unschedulable pod.

Working set is the memory measure the kubelet uses for eviction decisions, and it's what the OOM killer effectively compares to the limit. For a JVM, expect it to sit well above the heap: heap plus metaspace, thread stacks, code cache, and direct buffers. A working set that stays at 70 to 85 percent of the limit is normal; one that grows steadily toward 100 percent across hours is a leak or an undersized limit.

The throttling ratio is the one teams most often miss. In [cgroups](info:cgroups), a container with a CPU limit showed `nr_throttled 31` out of `nr_periods 31`: throttled in every period while doing CPU-bound work. In production that looks like this: average CPU usage on the dashboard is a comfortable 40 percent of the limit, yet p99 latency is high. Usage is averaged over seconds; throttling happens in 100 ms periods. A burst of garbage collection or a busy request can use the whole quota in 30 ms and then the container waits 70 ms with requests in flight. A throttled ratio above about 25 percent on a latency-sensitive service is worth acting on. [Resources and autoscaling](info:resources-autoscaling) covers the options: raise the limit, remove the CPU limit and rely on requests, or reduce the JVM's parallel GC threads.

## Alerts with an owner

The rule from [Metrics, traces and the RED method](info:observability-red) still holds: page on symptoms users feel, not on causes. Platform metrics mostly produce tickets, not pages. A pod restarting once a day is a bug to fix this week; it's not a reason to wake someone at 3 a.m. if the error rate is fine.

With the Prometheus Operator, alert rules are a Kubernetes object too:

```yaml
apiVersion: monitoring.coreos.com/v1
kind: PrometheusRule
metadata:
  name: orders
  labels:
    release: kube-prometheus-stack
spec:
  groups:
    - name: orders
      rules:
        - alert: OrdersCrashLooping
          expr: increase(kube_pod_container_status_restarts_total{namespace="orders"}[15m]) > 3
          for: 5m
          labels:
            severity: ticket
            team: orders
          annotations:
            summary: "{{ $labels.pod }} restarted more than 3 times in 15 minutes"
            runbook_url: https://runbooks.example.com/orders/crash-loop
        - alert: OrdersReplicasMissing
          expr: |
            kube_deployment_spec_replicas{deployment="orders"}
              - kube_deployment_status_replicas_available{deployment="orders"} > 0
          for: 15m
          labels:
            severity: ticket
            team: orders
          annotations:
            summary: "orders has had fewer available replicas than desired for 15 minutes"
            runbook_url: https://runbooks.example.com/orders/replicas-missing
```

Every alert carries three things: a `severity` that decides whether it pages, a `team` that Alertmanager routes on, and a `runbook_url` that says what to do ([Runbooks and on-call](info:runbooks-on-call) covers writing them). An alert without an owner gets ignored; an alert without a runbook gets the same five minutes of rediscovery every time it fires. The `for` clause matters here: a rollout makes replicas briefly unavailable by design, so `OrdersReplicasMissing` fires only if the gap outlasts any normal rollout.

The pages for this service come from its SLO, as burn-rate alerts on the RED metrics; [SLOs and error budgets](info:slos) builds those.

## Dashboards

One dashboard per service, read from the top down, answers most incidents:

1. **RED**, summed across pods: request rate, error ratio, p50 and p99 latency. Is anything wrong for users?
2. **Per pod**, the same latency and error panels split by `pod`. Is it all pods or one? One bad pod points at a node, a [hot connection](info:services-ingress), or a bad cache; all pods point at a dependency or a deploy.
3. **Saturation**: working set vs limit, throttling ratio, connection pool usage, and queue depth for the service's own resources.
4. **Platform**: restarts, ready pods, desired vs available replicas.
5. **Deploy markers**: an annotation on every panel when the image changed. Most incidents start with a change, and a vertical line at the right moment saves more time than any query.

Keep exploratory panels on a separate dashboard. The on-call one should fit on a screen.

## Cardinality on Kubernetes

Every distinct label combination is a separate time series in Prometheus, and Kubernetes multiplies them. With 20 routes, 5 status codes, and 12 histogram buckets, a latency histogram is 1,200 series per pod. Ten pods make 12,000. That's fine. But pod names change on every rollout: ten deploys a day create ten new sets of pods, each with fresh series, and the old series linger in Prometheus's head block for a couple of hours before they are compacted away. Add a label for user id or full URL path and the numbers stop being fine at all.

Three habits keep this under control. Never put unbounded values in labels; they belong in logs and traces, where the trace id ties them together. Aggregate away the `pod` label in recording rules for anything you keep long-term. And watch `prometheus_tsdb_head_series` on Prometheus itself, because the first symptom of a cardinality problem is Prometheus running out of memory, at which point you lose all your metrics at once.

## Traces across pods

Traces don't change much on Kubernetes. Each service sends spans to an OpenTelemetry Collector, usually running as a DaemonSet on each node or as a Deployment per cluster, which batches them, adds Kubernetes metadata (namespace, pod, node), samples, and exports to the tracing backend. The useful addition is that the node name and pod name on each span let you answer "are the slow requests all on one node?" directly from a trace search. The application-side setup is in java.info's [tracing](https://balaji1202.github.io/java.info/tracing.html) article.

```warn header="None of this was run here"
The Java logging example above was run. The YAML, the PromQL queries, and the alert rules were written against the documented APIs of the Prometheus Operator and kube-state-metrics but not executed against a cluster. If you try them on a local cluster with kube-prometheus-stack, check the label names in your Prometheus first: chart versions differ in small ways.
```

## Summary

- Applications log one JSON event per line to stdout; a node-level agent tails the kubelet's files, adds pod metadata, and ships them. Logs inside the pod vanish with it.
- OOM kills and platform actions never appear in application logs: check pod status (`OOMKilled`, exit 137) and Events, which expire after about an hour unless exported.
- Metrics come from three places: the app's `/metrics` (RED), kube-state-metrics (object state), and cAdvisor/node-exporter (actual usage from cgroups).
- A ServiceMonitor finds pods through a Service and a *named* port; one that matches nothing fails silently.
- Watch restarts and their reason, not-ready pods, desired vs available replicas, working set vs limit, and the CPU throttling ratio, which explains high latency at modest average CPU.
- Platform alerts are mostly tickets; pages come from SLO burn rates. Every alert needs a severity, an owning team, and a runbook link.
- Pod churn multiplies series. Keep labels bounded and aggregate away `pod` for long-term data.
