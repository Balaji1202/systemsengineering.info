# Kubernetes: the control loop

There are two ways to run three copies of the orders service. You can give commands: "start a copy on machine A, start one on B, start one on C", and then notice yourself when one dies and start another. Or you can declare what you want and let a system keep it true. Kubernetes takes the second approach. You describe the **desired state** ("three copies of the orders image, each with half a CPU and 512 MB, reachable under the name `orders`"), and Kubernetes keeps working to make reality match it.

Everything in the previous articles shows up here. Kubernetes starts containers with [namespaces](info:namespaces) and [cgroups](info:cgroups), runs the [image](info:container-images) your pipeline [built once](info:build-once-promote), and performs [rolling updates](info:deployment-strategies) for you. This article explains the one idea that makes its behavior predictable, the handful of objects you need, and how to look at a cluster when something is wrong.

## The control loop

Every Kubernetes feature is implemented by a **controller**, a program that runs the same loop forever:

1. Observe the actual state.
2. Compare it with the desired state.
3. If they differ, take one action that reduces the difference.

It doesn't matter *how* the difference arose: a crash, a deploy, a node dying, someone deleting the wrong thing. The controller sees a gap and closes it. That's why Kubernetes heals itself without special code for each kind of failure. This style is called **reconciliation**.

A few lines of Java show the idea. The desired state is a number of replicas; things happen to the world at certain ticks; the controller never asks why:

```java
import java.util.ArrayList;
import java.util.List;

public class Reconcile {
    static int desired = 3;
    static final List<String> running = new ArrayList<>();
    static int nextId = 1;

    // The controller: observe, compare, act. It never asks why there is a gap.
    static void reconcile(int t) {
        while (running.size() < desired) {
            String pod = "orders-" + nextId++;
            running.add(pod);
            System.out.printf("t=%d: %d running, want %d -> created %s%n", t, running.size() - 1, desired, pod);
        }
        while (running.size() > desired) {
            String pod = running.removeLast();
            System.out.printf("t=%d: %d running, want %d -> deleted %s%n", t, running.size() + 1, desired, pod);
        }
    }

    public static void main(String[] args) {
        for (int t = 0; t <= 10; t++) {
            switch (t) {                                   // things that happen to the world
                case 3 -> System.out.println("t=3: " + running.removeFirst() + " crashed");
                case 5 -> { desired = 5; System.out.println("t=5: someone sets replicas to 5"); }
                case 7 -> System.out.println("t=7: a node dies, taking " + running.remove(1) + " with it");
                case 9 -> { desired = 2; System.out.println("t=9: someone sets replicas to 2"); }
                default -> { }
            }
            reconcile(t);
        }
        System.out.println("final: " + running);
    }
}
```

```
t=0: 0 running, want 3 -> created orders-1
t=0: 1 running, want 3 -> created orders-2
t=0: 2 running, want 3 -> created orders-3
t=3: orders-1 crashed
t=3: 2 running, want 3 -> created orders-4
t=5: someone sets replicas to 5
t=5: 3 running, want 5 -> created orders-5
t=5: 4 running, want 5 -> created orders-6
t=7: a node dies, taking orders-3 with it
t=7: 4 running, want 5 -> created orders-7
t=9: someone sets replicas to 2
t=9: 5 running, want 2 -> deleted orders-7
t=9: 4 running, want 2 -> deleted orders-6
t=9: 3 running, want 2 -> deleted orders-5
final: [orders-2, orders-4]
```

A crash, a scale-up, a dead node and a scale-down are all handled by the same ten lines. Notice also what the operator *did*: they never said "restart the crashed pod" or "start two more". They only changed the desired number. That's what **declarative** means, and it's why you work with Kubernetes by editing files that describe what you want and applying them, instead of running a sequence of commands.

## The objects you need

Kubernetes has dozens of object types. These are the ones a service needs.

- **Pod**: the smallest unit Kubernetes runs. One or more containers that share a network namespace (so they talk over `localhost`) and can share volumes. Usually one container per pod. Pods are **disposable**: they're replaced, not repaired, and each replacement gets a new name and a new IP address. Never depend on a particular pod.
- **ReplicaSet**: a controller that keeps N identical pods running. You rarely create one yourself.
- **Deployment**: what you normally create for a stateless service. It manages ReplicaSets: when you change the pod template (a new image, say), it creates a new ReplicaSet and shifts pods from the old one to the new one gradually. That's the rolling update from [Deployment strategies](info:deployment-strategies), with `maxSurge` and `maxUnavailable` as settings.
- **Service**: a stable name and virtual IP address in front of a changing set of pods. It selects pods by **label** and spreads connections across the ones that are **ready**. Other services call `http://orders`, never a pod's IP.
- **ConfigMap** and **Secret**: configuration and credentials, handed to pods as environment variables or files. They're how the same image gets different configuration in each environment.
- **Namespace**: a named partition of the cluster, for a team or an environment. (Unrelated to the Linux namespaces of the first article, despite the name.)
- **Node**: a machine, virtual or physical, that runs pods.

Labels are the glue. A Deployment's pods carry a label such as `app: orders`; the Deployment finds its pods by that label, and so does the Service. A typo in a label silently disconnects things, which is the first thing to check when a Service has no pods behind it.

## The architecture

A cluster has a **control plane** that stores and acts on the desired state, and **worker nodes** that run the pods.

![kubectl talks to the API server; etcd stores state; the scheduler and controllers watch the API server; each node's kubelet runs its pods through containerd](kubernetes-architecture.svg)

- The **API server** is the front door. Everything (you with `kubectl`, every controller, every node) reads and writes cluster state through it.
- **etcd** is a consistent key-value store that holds that state. It replicates with the Raft consensus algorithm, which [Raft](info:raft) explains.
- The **scheduler** picks a node for each new pod, based on the resources the pod requests and the space left on each node.
- The **controllers** run reconciliation loops like the one above, one per kind of object.
- On each node, the **kubelet** watches for pods assigned to its node, asks the container runtime (usually containerd) to start their containers, runs their health checks, and reports their status back.

When you run `kubectl apply -f orders.yaml`, all you do is write desired state into the API server. Nothing starts because of `kubectl`. The Deployment controller notices the new Deployment and creates a ReplicaSet; the ReplicaSet controller notices it has zero pods and creates three; the scheduler notices three unscheduled pods and assigns them to nodes; each kubelet notices its new pod and starts the container. A chain of independent loops, each watching for the previous one's output.

## A Deployment, a Service and some configuration

Here's the orders service from [Build once, promote everywhere](info:build-once-promote), described for Kubernetes. Three documents in one file, separated by `---`; save it as `orders.yaml`:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: orders-config
data:
  APP_ENV: staging
  DB_HOST: postgres.staging.svc.cluster.local
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: orders
  labels:
    app: orders
spec:
  replicas: 3
  selector:
    matchLabels:
      app: orders
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxSurge: 1
      maxUnavailable: 0
  template:
    metadata:
      labels:
        app: orders
    spec:
      containers:
        - name: orders
          image: ghcr.io/example/orders:3f9a1c2
          ports:
            - containerPort: 8080
          envFrom:
            - configMapRef:
                name: orders-config
          resources:
            requests:
              cpu: 250m
              memory: 384Mi
            limits:
              memory: 512Mi
          readinessProbe:
            httpGet:
              path: /version
              port: 8080
            periodSeconds: 5
---
apiVersion: v1
kind: Service
metadata:
  name: orders
spec:
  selector:
    app: orders
  ports:
    - port: 80
      targetPort: 8080
```

Read it top to bottom:

- The **ConfigMap** holds this environment's settings. `envFrom` turns every key into an environment variable in the container, which is exactly what `OrdersApi` reads. Production gets the same Deployment with a different ConfigMap.
- `replicas: 3` is the desired count. The `selector` says "my pods are the ones labeled `app: orders`", and the `template` is the pod to stamp out, carrying that label.
- The `strategy` is a rolling update that never drops below three ready pods.
- The `image` is tagged with the commit SHA, never `latest`.
- **`resources`** connects straight to [cgroups](info:cgroups). The `requests` are what the scheduler reserves on a node for this pod: a quarter of a CPU and 384 MB. The `limits` become the cgroup's `memory.max`, so going over 512 MB means an OOM kill. There's no CPU limit here, which avoids throttling; [Resources, limits and autoscaling](info:resources-autoscaling) discusses that choice.
- The **readiness probe** is how Kubernetes decides a pod may receive traffic, and how a rolling update knows a new pod is "ready". It deserves a whole article: [Probes and zero-downtime rollouts](info:probes-rollouts).
- The **Service** gives the pods one stable name, `orders`, on port 80, and forwards to port 8080 of whichever ready pods carry the label.

Credentials go into a **Secret** instead of a ConfigMap, referenced the same way (`secretRef` or `secretKeyRef`). A Secret is kept separately so that access to it can be restricted, but by default its values are only base64-encoded, not encrypted: anyone allowed to read it can decode it in one command. [Kubernetes configuration and secrets](info:k8s-config-secrets) covers what makes them actually safe.

```warn header="Pods are cattle, not pets"
It's tempting to `kubectl exec` into a pod and fix something by hand. The fix disappears the next time the pod is replaced, which may be in five minutes. Change the files, apply them, and let the controllers roll the change out.
```

## Everyday commands

```bash
kubectl apply -f orders.yaml                 # declare the desired state
kubectl get pods -o wide                     # actual state: status, restarts, node, IP
kubectl rollout status deployment/orders     # follow a rolling update
kubectl rollout undo deployment/orders       # go back to the previous ReplicaSet
kubectl scale deployment/orders --replicas=5 # works, but better: edit the file and apply
```

The golden rule: **the desired state lives in files in version control**. A `kubectl scale` or `kubectl edit` changes the cluster without changing the files, and the next `apply` from the repository silently undoes it. Teams that use GitOps ([Build once, promote everywhere](info:build-once-promote#gitops-in-one-paragraph)) don't run these commands against production at all.

## When something is wrong

Four commands answer most questions, in this order:

```bash
kubectl get pods                             # what state is each pod in?
kubectl describe pod <name>                  # why? read the Events section at the bottom
kubectl logs <pod> --previous                # what did the last crashed container print?
kubectl get events --sort-by=.lastTimestamp  # recent events across the namespace
```

The status column of `kubectl get pods` tells you where to look:

| Status | Usual cause | Where to look |
|---|---|---|
| `ErrImagePull`, `ImagePullBackOff` | Wrong image name or tag, or no credentials for a private registry | `describe pod`: the failed pull and its reason |
| `CrashLoopBackOff` | The process exits right after starting, so Kubernetes restarts it with growing delays | `logs --previous`: often missing or wrong configuration |
| `Pending` | No node has room for the pod's requests | `describe pod`: "0/3 nodes are available: insufficient memory" |
| `CreateContainerConfigError` | A referenced ConfigMap or Secret doesn't exist | `describe pod`: names the missing object |
| `Running` but `0/1` ready | The readiness probe fails | `describe pod`: probe failures; the app's logs |
| `OOMKilled` (in `describe` as the last state) | The container went over its memory limit | Exit code 137; compare usage with the limit |

The **Events** at the bottom of `kubectl describe` are the most underused source of truth in Kubernetes: they record the scheduler's decision, each image pull, each probe failure and each kill, with timestamps. Read them before guessing. [The cluster drill](info:cluster-drill) has you break a cluster ten ways to practice this.

## Try it on a local cluster

You can run a real cluster on your laptop with **kind** (Kubernetes in Docker), which runs each node as a Docker container. You need two tools: `kind` itself ([kind.sigs.k8s.io](https://kind.sigs.k8s.io), or `brew install kind` on a Mac) and `kubectl`, the command-line client ([kubernetes.io/docs/tasks/tools](https://kubernetes.io/docs/tasks/tools/); Docker Desktop already includes it). Then:

```bash
kind create cluster --name lab
kubectl get nodes
```

A kind cluster can't see your local Docker images; load the one from [Build once, promote everywhere](info:build-once-promote) into it:

```bash
kind load docker-image orders:3f9a1c2 --name lab
```

In `orders.yaml`, set `image: orders:3f9a1c2`, then apply and watch:

```bash
kubectl apply -f orders.yaml
kubectl get pods -w
```

`-w` keeps watching and printing changes; press Ctrl+C to stop it. You should see three pods go from `ContainerCreating` to `Running` with `1/1` ready. Then try the control loop for real:

```bash
kubectl delete pod <one of the pod names>
kubectl get pods
```

A replacement with a new name appears within seconds, because the ReplicaSet saw two pods where it wanted three. To call the service from your laptop, forward a local port to the Service:

```bash
kubectl port-forward svc/orders 8080:80
curl -s localhost:8080/version
```

Change `APP_ENV` in the ConfigMap, apply again, and call `/version`: nothing changes. Environment variables are read when a container starts, and changing a ConfigMap doesn't restart pods. `kubectl rollout restart deployment/orders` rolls new pods that pick it up. When you're done, `kind delete cluster --name lab` removes everything.

```warn header="Don't use latest with a local image"
With the tag `latest`, Kubernetes defaults to pulling the image from a registry on every start, ignoring the copy you loaded, and the pods fail with `ErrImagePull`. Any other tag uses the local copy if it's present.
```

## When not to use Kubernetes

Kubernetes solves real problems: many services, many machines, frequent deploys, self-healing, bin-packing workloads onto nodes. It's also a large system to operate, secure and upgrade. One or two services with steady traffic often run perfectly well on a managed container platform or a couple of virtual machines with a load balancer. Adopt it when its problems are your problems, and prefer a managed control plane (EKS, GKE, AKS) over running your own.

Kubernetes also doesn't fix application problems. A process that crashes on every start gets restarted forever, as `CrashLoopBackOff`. A service that can't handle more load doesn't get faster with more pods if the database is the bottleneck.

## Summary

- Kubernetes is declarative: you write desired state, and controllers run reconciliation loops (observe, compare, act) that close any gap, whatever caused it.
- Pods are disposable groups of containers sharing a network namespace; Deployments manage ReplicaSets of pods and perform rolling updates; Services give a stable name to the ready pods with matching labels.
- ConfigMaps and Secrets give the same image different configuration per environment. Secrets are only base64-encoded by default.
- Resource requests drive scheduling; limits become cgroup limits. Readiness decides who gets traffic.
- `kubectl apply` only writes desired state; the API server, etcd, the scheduler, controllers and kubelets do the rest.
- Keep desired state in version control. To debug, use `get`, `describe` (read the Events), `logs --previous` and `get events`.
