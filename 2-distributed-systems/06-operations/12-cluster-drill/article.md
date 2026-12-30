deep: true

---

# The cluster drill: break it and fix it

This is a deep dive: a hands-on drill on a local cluster, building on the debugging commands in [Kubernetes](info:kubernetes). You can skip it and continue with [SLOs, error budgets and burn-rate alerts](info:slos).

The fastest way to learn what a failure looks like is to cause it on purpose, in a place where nothing is at stake. Reading `kubectl describe` for the first time during a real incident is slow and stressful. Reading it for the twentieth time, during a drill, is routine.

In this drill you break a running deployment in ten different ways, one at a time, and diagnose each using only the standard tools. Every break is a single command against the live cluster, and every fix is the same: re-apply the files from version control.

## Setup

You need the kind cluster and the `orders.yaml` (ConfigMap, Deployment and Service) from [Kubernetes](info:kubernetes#try-it-on-a-local-cluster), applied and healthy:

```bash
kubectl apply -f orders.yaml
kubectl rollout status deployment/orders
kubectl get pods
```

All three pods should be `Running` and `1/1` ready.

## The toolkit, and a method

Five commands answer most questions:

```bash
kubectl get pods -o wide                         # state, restarts, node
kubectl describe pod <name>                      # the Events at the bottom: the why
kubectl logs <pod> --previous                    # output of the last crashed container
kubectl get events --sort-by=.lastTimestamp      # everything recent, namespace-wide
kubectl get endpointslices -l kubernetes.io/service-name=orders   # who receives traffic
```

The method matters as much as the commands:

1. **Look at the symptom first**, before reading the cause in the table below.
2. **Write down a hypothesis** before running the next command: "I think the image doesn't exist." Then check it. This is the habit that separates diagnosing from flailing.
3. **Fix it the way you would in production**: change the file (here, simply re-apply it), apply, and verify the state.
4. **Record it**: what you broke, what you saw, what told you the cause, how long it took.

## The ten breaks

Run each break, observe, diagnose, then restore with `kubectl apply -f orders.yaml` (and `kubectl rollout status deployment/orders`) before the next one. Breaks that change a setting the file already has are undone by re-applying the file; that's the golden rule from the Kubernetes article working for you.

There's one catch. `kubectl apply` only removes fields that an earlier `apply` of the file set. Breaks 5, 8 and 10 *add* a field the file never mentions (an `env` list, a liveness probe, a disk limit), so re-applying leaves it in place. After those three, run `kubectl rollout undo deployment/orders`, which puts back the previous pod template, then apply the file as usual.

**1. An image that doesn't exist.**

```bash
kubectl set image deployment/orders orders=ghcr.io/example/orders:does-not-exist
```

**2. Configuration that makes the process exit.** `OrdersApi` refuses to start without `APP_ENV`:

```bash
kubectl patch configmap orders-config --type merge -p '{"data":{"APP_ENV":""}}'
kubectl rollout restart deployment/orders
```

**3. A memory limit far below what a JVM needs.**

```bash
kubectl set resources deployment/orders --limits=memory=20Mi --requests=memory=20Mi
```

**4. A request no node can satisfy.**

```bash
kubectl set resources deployment/orders --requests=cpu=100
```

**5. A Secret that doesn't exist.**

```bash
kubectl patch deployment orders --type json -p '[{"op":"add","path":"/spec/template/spec/containers/0/env","value":[{"name":"DB_PASSWORD","valueFrom":{"secretKeyRef":{"name":"orders-db-typo","key":"password"}}}]}]'
```

**6. A readiness probe on the wrong path.**

```bash
kubectl patch deployment orders --type json -p '[{"op":"replace","path":"/spec/template/spec/containers/0/readinessProbe/httpGet/path","value":"/nope"}]'
```

**7. A Service selector with a typo.**

```bash
kubectl patch service orders -p '{"spec":{"selector":{"app":"order"}}}'
```

**8. A liveness probe that always fails.**

```bash
kubectl patch deployment orders --type json -p '[{"op":"add","path":"/spec/template/spec/containers/0/livenessProbe","value":{"httpGet":{"path":"/nope","port":8080},"periodSeconds":5,"failureThreshold":2}}]'
```

**9. No schedulable node.**

```bash
kubectl cordon lab-control-plane
kubectl delete pod -l app=orders
```

(`lab-control-plane` is the only node of a default kind cluster named `lab`; `kubectl get nodes` shows the name.) Afterwards, `kubectl uncordon lab-control-plane`, because re-applying the file doesn't touch nodes.

**10. A pod that fills its local disk.**

```bash
kubectl patch deployment orders --type json -p '[{"op":"add","path":"/spec/template/spec/containers/0/resources/limits/ephemeral-storage","value":"10Mi"}]'
kubectl rollout status deployment/orders
kubectl exec deploy/orders -- dd if=/dev/zero of=/tmp/fill bs=1M count=50
```

The kubelet checks disk usage periodically, so the eviction can take a minute. (Local clusters that run nodes inside containers don't always report container disk usage; if nothing happens, this one needs a real node.)

## What you should find

Try each break before reading this. The wording of messages varies a little between Kubernetes versions; the shape doesn't.

| # | Symptom | Where the cause shows | Cause |
|---|---|---|---|
| 1 | New pods in `ErrImagePull`, then `ImagePullBackOff`; old pods keep serving | `describe pod`: the failed pull, "not found" | The tag doesn't exist |
| 2 | New pod in `CrashLoopBackOff`, restart count rising; rollout stalls | `logs --previous`: `missing required configuration: APP_ENV` | Bad configuration; the process exits at start |
| 3 | New pod restarting; `Last State: Terminated, Reason: OOMKilled, Exit Code: 137` | `describe pod` | The JVM alone needs more than 20 MiB |
| 4 | New pod stays `Pending`; rollout stalls | `describe pod`: `0/1 nodes are available: 1 Insufficient cpu` | The request exceeds every node's capacity |
| 5 | New pod in `CreateContainerConfigError`; rollout stalls | `describe pod`: `secret "orders-db-typo" not found` | A missing referenced object |
| 6 | New pod `Running` but `0/1` ready; rollout stalls | `describe pod`: `Readiness probe failed: HTTP probe failed with statuscode: 404` | The probe path is wrong |
| 7 | All pods healthy, but calls to the Service fail | EndpointSlice has no addresses; `kubectl get pods --show-labels` vs the selector | Label and selector don't match |
| 8 | Pods `Running`, restart count climbing every few seconds | `describe pod`: `Liveness probe failed`, then `Container orders failed liveness probe, will be restarted` | Liveness fails; the kubelet restarts the container |
| 9 | Replacement pods `Pending` | `describe pod`: the node is unschedulable | No node accepts new pods |
| 10 | Pod `Evicted`, a replacement starts | `get events`: ephemeral local storage usage exceeds the limit | The container wrote past its disk limit |

Notice a few things:

- **Breaks 1 to 6 caused no outage.** Each changed the pod template, so each started a rolling update, and with `maxUnavailable: 0` a new pod that never becomes ready stalls the rollout while the old pods keep serving. That's the design from [Probes and zero-downtime rollouts](info:probes-rollouts) paying off. `kubectl rollout undo`, or re-applying the file, ends the stall.
- **Break 2 has a delayed fuse.** The ConfigMap isn't part of the pod template, so the *old* pods also get the bad value the next time any of them restarts. A configuration change that isn't versioned with the rollout can hurt pods that were never deployed. Versioned ConfigMap names, or a hash annotation ([Kubernetes configuration and secrets](info:k8s-config-secrets)), close that gap.
- **Break 8 rolled out completely.** The new pods passed readiness, so the rollout went ahead, and only then did liveness start restarting every pod. The rollout gate only catches what fails before a pod is ready.
- **Breaks 7 and 9 needed no rollout at all** to take the service down, and break 7 is invisible from the pods' side: every pod is healthy. Only the EndpointSlice, or a request through the Service, shows it.
- **Logs and Events answer different questions.** Logs say what the process said (break 2). Events say what Kubernetes did to it (all the others). Read both.

## Two bigger tests

Once the single breaks are routine, test the system's resilience as a whole. Run a request loop from inside the cluster in one terminal, as in [Probes and zero-downtime rollouts](info:probes-rollouts#prove-it), and in another:

1. **Kill random pods** every few seconds:

   ```bash
   for i in $(seq 1 20); do
     kubectl delete pod "$(kubectl get pods -l app=orders -o name | shuf -n1)" --wait=false
     sleep 5
   done
   ```

   Do requests fail? Each deletion goes through the graceful shutdown path; with readiness and draining in place, failures should be rare or zero. Forced deletions (`--grace-period=0 --force`) skip the drain, and some requests will fail: that's what a crashing node looks like.

2. **Drain a node** in a multi-node cluster (a kind configuration with worker nodes): `kubectl drain <node> --ignore-daemonsets`. Pods move to other nodes. Does the PodDisruptionBudget hold? Any failed requests?

Breaking things deliberately to test resilience has a name, **chaos engineering**, popularized by Netflix. The principle: resilience you haven't tested is resilience you only hope for.

```warn header="Fix the file, not the cluster"
In a real incident, `kubectl edit` and `kubectl patch` are tempting because they're fast. If you use one to stop the bleeding, put the same change into version control immediately, or the next deploy brings the problem back. Many teams with GitOps make the cluster reject manual changes entirely.
```

## Summary

- Practice failures on purpose, so that real incidents look familiar. Write down a hypothesis before each command.
- `get pods`, `describe pod` (the Events), `logs --previous`, `get events` and the Service's EndpointSlices answer most questions.
- Pull errors, crash loops, OOM kills, pending pods, missing objects, failing probes and label mismatches each have a distinct symptom and a distinct place where the cause shows.
- With readiness and `maxUnavailable: 0`, bad rollouts stall harmlessly, but only for failures that show before a pod is ready, and only for changes that go through the pod template.
- Logs tell you what the process said; Events tell you what Kubernetes did.
- Fix through the files in version control; re-applying them undoes drift in the fields they set. Fields added by hand need a `rollout undo` or a delete and re-create.
