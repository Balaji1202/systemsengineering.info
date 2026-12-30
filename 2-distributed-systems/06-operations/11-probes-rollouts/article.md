# Probes and zero-downtime rollouts

A deploy of the orders service replaces every running copy. If a new copy gets traffic before it has finished starting, or an old copy is killed while it is still serving requests, some users see errors for every deploy. The goal is a **zero-downtime rollout**: during a deploy, not one request fails.

[Deployment strategies](info:deployment-strategies) showed the arithmetic of a rolling update, and every step of it depended on one phrase: "when the new pod is ready". [Kubernetes](info:kubernetes) said that only ready pods get traffic from a Service. This article makes "ready" precise, and covers the other half that people forget: how a pod leaves without dropping the requests it's serving. Three parts have to cooperate: **probes**, **graceful shutdown**, and a rollout that never removes capacity before its replacement is ready.

## Three probes, three questions

The kubelet on each node runs **probes** against every container: an HTTP request, a TCP connection or a command, repeated on a schedule. There are three kinds, and each asks a different question with a different consequence:

| Probe | Question | When it fails |
|---|---|---|
| **Startup** | Has the application finished starting? | Keeps checking; the other two probes wait. Past its limit, the container is restarted. |
| **Readiness** | Should this pod receive traffic right now? | The pod is removed from the Service's endpoints. It is **not** restarted. |
| **Liveness** | Is this process stuck beyond recovery? | The container is **restarted**. |

For a service with the two endpoints from [The ingestion API](info:ingestion-api), `/healthz` ("the process is alive") and `/readyz` ("I can serve: my database answers and I'm not shutting down"), the probes look like this:

```yaml
startupProbe:
  httpGet: { path: /healthz, port: 8080 }
  periodSeconds: 2
  failureThreshold: 30        # up to 60 s to start
readinessProbe:
  httpGet: { path: /readyz, port: 8080 }
  periodSeconds: 5
  failureThreshold: 2         # out of rotation after about 10 s of failures
livenessProbe:
  httpGet: { path: /healthz, port: 8080 }
  periodSeconds: 10
  failureThreshold: 3         # restarted after about 30 s of failures
```

The **startup** probe exists for slow starters: a JVM that warms caches or runs migrations may need a minute. Without it, you'd have to give the liveness probe a long delay, which would also make it slow to notice a real hang later. With it, liveness only begins once startup has succeeded.

The thresholds are a trade-off you should be able to justify. `periodSeconds × failureThreshold` is roughly how long a broken pod keeps receiving traffic (readiness) or keeps running (liveness). Too long and users hit broken pods; too short and a garbage-collection pause or a burst of load takes healthy pods out of rotation, which pushes their load onto the rest.

## The liveness trap

**A liveness probe must check only this process, never its dependencies.**

Suppose `/healthz` ran `SELECT 1` against the database. The database has a slow minute. Every pod fails liveness at the same moment, and Kubernetes restarts **all of them**, at once. A database blip has become a total outage, and the restart adds a thundering herd: every pod reconnects and warms up together, hitting the struggling database even harder.

Put the dependency check in **readiness** instead. When the database is unreachable, pods stop receiving traffic but keep running, and they return the moment the database does, with warm caches and open pools. Keep liveness trivial: "can this process answer an HTTP request at all?"

```warn header="Readiness can take everyone out too"
Readiness that checks *every* downstream dependency has a milder version of the same problem: if an optional dependency (a recommendations service, say) goes down, every pod becomes not ready and the whole service disappears. Check in readiness only what the pod truly can't serve without.
```

Do you need a liveness probe at all? A process that crashes is restarted anyway. Liveness only helps with a process that's alive but stuck, such as a deadlock. If your service has never hung that way, a missing liveness probe is safer than a wrong one.

## How a pod leaves

Rolling updates, scale-downs and node maintenance all delete pods. When a pod is deleted, two things start **at about the same time**:

1. The pod is removed from the Service's endpoints. This change has to travel to every node's proxy, to any ingress controller and to any external load balancer, which takes from milliseconds to a few seconds.
2. The kubelet runs the container's `preStop` hook, if there is one, and then sends `SIGTERM` to the process.

If the process stops accepting connections the instant it gets `SIGTERM`, requests that were routed to it a moment earlier, by a proxy that hadn't heard the news yet, fail. This is the most common cause of errors during otherwise correct rollouts.

The fix is to keep serving for a few seconds after the shutdown starts, so that the endpoint removal can catch up, then stop taking new connections, finish the requests in flight, and exit:

![Timeline of a pod's shutdown: endpoint removal spreads while a preStop sleep keeps the pod serving, then SIGTERM starts the drain, all within the termination grace period, after which SIGKILL](probes-rollouts-shutdown.svg)

If the process is still running when **`terminationGracePeriodSeconds`** (30 seconds by default) runs out, counted from the start of the shutdown, it gets `SIGKILL`.

There are two ways to get the "keep serving" pause. The first needs no code: a `preStop` hook that sleeps.

```yaml
lifecycle:
  preStop:
    exec:
      command: ["sleep", "5"]
```

`SIGTERM` is sent only after the hook finishes. Kubernetes 1.30 and later also accept a built-in sleep action, `preStop: { sleep: { seconds: 5 } }`, which works in images that contain no `sleep` program.

The second is to build the pause into the application, which also lets readiness fail immediately. Here's a minimal Java service that does it in a shutdown hook. The JVM runs shutdown hooks when it receives `SIGTERM`:

```java
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.time.LocalTime;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

public class OrdersApi {
    static final AtomicBoolean draining = new AtomicBoolean(false);

    public static void main(String[] args) throws Exception {
        long drainMillis = Long.parseLong(System.getenv().getOrDefault("DRAIN_MS", "5000"));
        var server = HttpServer.create(new InetSocketAddress(8080), 0);
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());

        // Liveness: is this process able to serve at all? No dependency checks.
        server.createContext("/healthz", ex -> send(ex, 200, "ok"));
        // Readiness: should this instance receive new traffic right now?
        server.createContext("/readyz", ex -> {
            if (draining.get()) send(ex, 503, "draining");
            else send(ex, 200, "ready");
        });
        server.createContext("/orders/slow", ex -> {
            sleep(3000);                                   // a slow request that must not be cut off
            send(ex, 200, "order report done");
        });

        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            log("SIGTERM: failing readiness, still serving");
            draining.set(true);
            sleep(drainMillis);                            // let load balancers stop sending traffic
            log("closing listener, waiting for in-flight requests");
            server.stop(20);                               // waits up to 20 s for exchanges to finish
            log("stopped cleanly");
        }));
        server.start();
        log("listening on :8080");
    }

    static void send(HttpExchange ex, int status, String body) throws IOException {
        byte[] bytes = (body + "\n").getBytes();
        ex.sendResponseHeaders(status, bytes.length);
        ex.getResponseBody().write(bytes);
        ex.close();
    }

    static void sleep(long ms) {
        try { Thread.sleep(ms); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
    }

    static void log(String message) {
        System.out.println(LocalTime.now().withNano(0) + " " + message);
    }
}
```

You can watch the sequence without a cluster. Save it as `src/OrdersApi.java` and package it with the same Dockerfile as in [Build once, promote everywhere](info:build-once-promote) (exec-form `ENTRYPOINT`, so the JVM is PID 1 and receives the signal), run it with a short drain, start a slow request, and send `SIGTERM` half a second later:

```bash
docker build -t orders-probe .
docker run -d --name orders -e DRAIN_MS=1000 -p 8080:8080 orders-probe
curl -s -w "slow request: %{http_code}\n" localhost:8080/orders/slow &
sleep 0.5; docker kill -s TERM orders

sleep 0.5; curl -s -o /dev/null -w "readyz %{http_code}\n" localhost:8080/readyz
curl -s -o /dev/null -w "healthz %{http_code}\n" localhost:8080/healthz
sleep 2; curl -s -o /dev/null -w "after close: %{http_code}\n" localhost:8080/healthz
```

```
readyz 503
healthz 200
order report done
slow request: 200
after close: 000
```

During the drain, readiness says 503 ("send me nothing new") while liveness still says 200 ("don't kill me"), and the process still answers. The slow request started before the signal and finished normally. After the listener closed, new connections are refused (`000`: no HTTP response). The container's log (`docker logs orders`):

```
04:33:54 listening on :8080
04:33:56 SIGTERM: failing readiness, still serving
04:33:57 closing listener, waiting for in-flight requests
04:33:59 stopped cleanly
```

`server.stop(20)` waited for the slow request to finish (about a second and a half here), then the process exited. `docker inspect orders --format '{{.State.ExitCode}}'` reports exit code 143 (128 + 15, "terminated by `SIGTERM`"), which is the normal result of a JVM shutting down on that signal. Remove the stopped container with `docker rm orders`.

```warn header="The signal has to reach the JVM"
None of this runs if the JVM never receives `SIGTERM`. A shell-form `ENTRYPOINT java ...` makes `sh` PID 1, and `sh` doesn't forward the signal; after the grace period the JVM is killed mid-request. Use the exec form, `ENTRYPOINT ["java", ...]`, as [Containerize the service](info:containerize) explains. [Namespaces](info:namespaces) covered why PID 1 is special.
```

The timings must nest: the drain pause plus your slowest request must fit inside `terminationGracePeriodSeconds`. For background workers, the grace period should cover the job in progress, or the job must be safe to retry when the worker is killed (the leases in [Workers and leases](info:workers-leases) make it so).

## Putting the rollout together

With readiness, graceful shutdown and `maxUnavailable: 0`, a rolling update of 3 replicas goes like this:

1. A new pod starts. Until its startup and readiness probes pass, it gets **no traffic**; the three old pods serve everything.
2. When it's ready, it joins the Service's endpoints, and the controller deletes one old pod.
3. The old pod leaves the endpoints and starts draining: still serving for a few seconds, then finishing in-flight work, then exiting.
4. Repeat until all pods are new.

If a new pod never becomes ready (a bad configuration, a missing table), the rollout simply **stalls**: the old pods keep serving, and `kubectl rollout status` waits until it reports the Deployment exceeded its progress deadline (`progressDeadlineSeconds`, 10 minutes by default). A stalled rollout is a good failure. Without a readiness probe, Kubernetes would consider the broken pods ready the moment they start, and roll the bad version out to everyone.

Node maintenance deletes pods too. Two settings keep it from taking all replicas at once:

- A **PodDisruptionBudget** says how many pods of an application must stay available during voluntary disruptions such as node drains:

  ```yaml
  apiVersion: policy/v1
  kind: PodDisruptionBudget
  metadata:
    name: orders
  spec:
    minAvailable: 2
    selector:
      matchLabels:
        app: orders
  ```

- **Topology spread constraints** ask the scheduler to spread replicas across nodes (and zones), so that one machine failing doesn't take every replica with it:

  ```yaml
  topologySpreadConstraints:
    - maxSkew: 1
      topologyKey: kubernetes.io/hostname
      whenUnsatisfiable: ScheduleAnyway
      labelSelector:
        matchLabels:
          app: orders
  ```

  This goes in the pod template's `spec`, next to `containers`.

## Prove it

"Zero downtime" is a claim; test it. Run a loop that sends requests to the Service continuously during a rollout, and count the failures. On a local cluster:

```bash
kubectl port-forward svc/orders 8080:80 &
while true; do curl -s -o /dev/null -w "%{http_code}\n" localhost:8080/healthz; sleep 0.05; done > codes.txt
```

Start the rollout in another terminal (`kubectl rollout restart deployment/orders`), wait until it finishes, stop the loop with Ctrl+C, and count the results with `sort codes.txt | uniq -c`. A correct setup shows only `200`s.

```smart header="A port-forward isn't a real client path"
`kubectl port-forward` connects to one pod and doesn't follow endpoint changes, so it isn't a fair test of the rollout. Run the loop from a pod inside the cluster against `http://orders`, for example with `kubectl run loadtest --rm -it --image=curlimages/curl -- sh`. That exercises the Service the way your other services do.
```

Then break one thing at a time and watch the errors appear: remove the readiness probe; change the `ENTRYPOINT` to the shell form; set `maxUnavailable: 3`. Seeing each failure once is the best way to remember why each part exists.

## Summary

- Startup protects slow starts; readiness controls traffic without restarting; liveness restarts a stuck process.
- Liveness checks only the process itself. Dependency checks belong in readiness, and only for dependencies the pod truly can't serve without.
- A deleted pod is removed from endpoints and sent `SIGTERM` at about the same time. Keep serving for a few seconds (a `preStop` sleep or an in-app drain), then finish in-flight requests and exit.
- The drain plus the slowest request must fit in `terminationGracePeriodSeconds`, and the signal must reach the JVM (exec-form `ENTRYPOINT`).
- With readiness and `maxUnavailable: 0`, a broken release stalls instead of rolling out. PodDisruptionBudgets and topology spread protect against node maintenance and failures.
- Prove zero downtime with a request loop during a rollout, from inside the cluster.
