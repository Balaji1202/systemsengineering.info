deep: true

---

# Services, DNS and Ingress

This is a deep dive: it goes beyond the overview of Services in [Kubernetes](info:kubernetes) into how traffic actually reaches a pod, from inside the cluster and from the internet. You can skip it and continue with [Probes and zero-downtime rollouts](info:probes-rollouts).

Clients reach a service by name, such as `orders`, not by IP address, and DNS and load balancers decide which machine answers. Inside a cluster this is harder than usual, because the machines change constantly: pods are created, killed and rescheduled, each time with a new IP address. A **Service** gives a changing set of pods one stable name and address, and an **Ingress** (or its successor, the Gateway API) brings outside HTTP traffic to the right Service.

## How a Service works

A Service has a **selector** that matches pod labels, a stable **virtual IP** (the "cluster IP"), and a DNS name:

```yaml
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

Three pieces of machinery cooperate to make `http://orders` work:

1. **The endpoints.** A controller watches pods with the label `app: orders` and records the IP and port of each **ready** one in **EndpointSlice** objects. When a pod starts, becomes ready, fails readiness or is deleted, the slices change within moments.
2. **Cluster DNS.** CoreDNS answers `orders` (from the same namespace) or `orders.<namespace>.svc.cluster.local` (from anywhere) with the Service's virtual IP.
3. **kube-proxy.** On every node, it programs the kernel's packet filtering (iptables or IPVS rules, or nftables in newer versions) so that a connection to the virtual IP is rewritten to go to one of the ready pods. The virtual IP doesn't belong to any machine; it exists only in those rules.

You can watch the first two from inside the cluster with a throwaway pod:

```bash
kubectl run dns-test --rm -it --image=busybox:1.37 --restart=Never -- nslookup orders
kubectl get endpointslices -l kubernetes.io/service-name=orders
```

`nslookup` prints the Service's cluster IP. The EndpointSlice lists one address per ready pod. Scale the Deployment to 1 and then 6 replicas, and watch the list follow.

```warn header="Only ready pods get traffic"
A pod that fails its readiness probe is removed from the EndpointSlice, but not restarted. That makes readiness part of your service's correctness, not decoration: it's the only thing that keeps traffic away from a pod that's starting, overloaded or shutting down. [Probes and zero-downtime rollouts](info:probes-rollouts) covers it.
```

## Balancing happens per connection

Here's a detail that surprises nearly every team at some point: a Service balances **connections**, not requests. kube-proxy picks a pod when a TCP connection is opened. Every request sent over that connection afterwards goes to the same pod.

Most HTTP clients keep connections open and reuse them (keep-alive in HTTP/1.1, and one long-lived multiplexed connection in HTTP/2 and gRPC). So one busy client with one connection sends all its traffic to one pod, however many pods exist.

This program reproduces the effect without a cluster. It starts three "pods" (tiny HTTP servers that answer with their name) and a "Service": a TCP proxy that picks a pod round robin for each new connection and then just copies bytes, as kube-proxy's rules effectively do:

```java
import com.sun.net.httpserver.HttpServer;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.concurrent.atomic.AtomicInteger;

public class ConnectionBalancing {
    public static void main(String[] args) throws Exception {
        // Three "pods", each answering with its own name.
        List<Integer> pods = List.of(startPod("orders-a"), startPod("orders-b"), startPod("orders-c"));
        // A "Service": picks a pod per TCP connection, round robin, then just copies bytes.
        int servicePort = startProxy(pods);
        URI uri = URI.create("http://localhost:" + servicePort + "/");

        var shared = HttpClient.newHttpClient();                   // keeps its connection open
        Map<String, Integer> keepAlive = new TreeMap<>();
        for (int i = 0; i < 30; i++) {
            keepAlive.merge(call(shared, uri), 1, Integer::sum);
        }
        System.out.println("one keep-alive client : " + keepAlive);

        Map<String, Integer> fresh = new TreeMap<>();
        for (int i = 0; i < 30; i++) {
            try (var client = HttpClient.newHttpClient()) {        // a new connection every time
                fresh.merge(call(client, uri), 1, Integer::sum);
            }
        }
        System.out.println("new connection each   : " + fresh);
        System.exit(0);
    }

    static String call(HttpClient client, URI uri) throws Exception {
        return client.send(HttpRequest.newBuilder(uri).build(), HttpResponse.BodyHandlers.ofString()).body();
    }

    static int startPod(String name) throws Exception {
        var server = HttpServer.create(new InetSocketAddress("localhost", 0), 0);
        server.createContext("/", ex -> {
            byte[] body = name.getBytes();
            ex.sendResponseHeaders(200, body.length);
            ex.getResponseBody().write(body);
            ex.close();
        });
        server.start();
        return server.getAddress().getPort();
    }

    static int startProxy(List<Integer> pods) throws Exception {
        var listener = new ServerSocket(0);
        var next = new AtomicInteger();
        Thread.startVirtualThread(() -> {
            while (true) {
                try {
                    Socket client = listener.accept();
                    int pod = pods.get(next.getAndIncrement() % pods.size());
                    Socket backend = new Socket("localhost", pod);
                    Thread.startVirtualThread(() -> pipe(client, backend));
                    Thread.startVirtualThread(() -> pipe(backend, client));
                } catch (Exception e) {
                    return;
                }
            }
        });
        return listener.getLocalPort();
    }

    static void pipe(Socket from, Socket to) {
        try (InputStream in = from.getInputStream(); OutputStream out = to.getOutputStream()) {
            in.transferTo(out);
        } catch (Exception ignored) {
            // one side closed: the connection is over
        }
    }
}
```

```
one keep-alive client : {orders-a=30}
new connection each   : {orders-a=10, orders-b=10, orders-c=10}
```

One client reusing its connection sent all 30 requests to `orders-a`. Thirty fresh connections were spread evenly. Both behaviors are "load balancing working correctly"; only one of them is what people expect.

In practice this shows up as one hot pod among idle ones, usually when a few callers produce most of the traffic: another service with a connection pool, or a gRPC client. And when you scale out, the new pods get nothing from the existing connections. The fixes:

- **Balance per request on the client side**: gRPC clients can resolve all pod addresses through a **headless Service** (below) and spread requests across them.
- **Put a proxy in the path that balances requests**: an ingress controller or a service mesh sidecar sees individual HTTP requests and can spread them.
- **Limit connection lifetime**, so that clients reconnect every few minutes and new pods get their share. Servers can do this by closing connections after a maximum age or number of requests.

## Service types

- **ClusterIP** (the default): reachable only inside the cluster.
- **NodePort**: also opens the same port (in the 30000 to 32767 range by default) on every node. Mostly useful for testing.
- **LoadBalancer**: also asks the cloud provider to create an external load balancer pointing at the nodes. Convenient, but it's one cloud load balancer, with its own bill, per Service.
- **Headless** (`clusterIP: None`): no virtual IP at all. DNS returns the IP of every ready pod instead, so clients can pick for themselves. Databases, Kafka brokers and gRPC clients that balance on their own use this.

## Ingress: HTTP from the outside

Giving every web-facing Service its own cloud load balancer is expensive and scatters TLS certificates everywhere. An **Ingress** describes HTTP routing rules (by host name and path) for one shared entry point. An **ingress controller**, a reverse proxy running in the cluster (NGINX, Traefik, HAProxy, Envoy-based ones, or a cloud provider's), reads the Ingress objects and configures itself to match:

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: shop
spec:
  ingressClassName: nginx
  tls:
    - hosts: [api.example.com]
      secretName: api-example-com-tls
  rules:
    - host: api.example.com
      http:
        paths:
          - path: /orders
            pathType: Prefix
            backend:
              service:
                name: orders
                port:
                  number: 80
          - path: /payments
            pathType: Prefix
            backend:
              service:
                name: payments
                port:
                  number: 80
```

- `ingressClassName` picks which controller handles this Ingress (a cluster can run several).
- `tls` names a Secret holding the certificate and key; the controller terminates TLS ([DNS, TCP and TLS](info:dns-tcp-tls)) and talks plain HTTP, or new TLS, to the pods.
- `rules` send `api.example.com/orders...` to the `orders` Service and `/payments...` to `payments`.

The ingress controller is also where request-level behavior lives: timeouts, maximum body size, redirects, rate limits, CORS headers. Each controller configures these differently, usually through annotations, which is part of why the **Gateway API** was created. It's the newer, richer Kubernetes API for the same job, with separate objects for the infrastructure (`Gateway`) and for each team's routes (`HTTPRoute`), and portable fields for things that were controller-specific annotations. The Ingress API is frozen: it still works and is widely used, but new features go into the Gateway API.

```warn header="The community ingress-nginx controller is retired"
The `nginx` class above is the most common example you'll find, but the Kubernetes project retired its community ingress-nginx controller in 2026: no new releases or security fixes. Existing clusters keep running it, so you'll still meet it. For a new cluster, pick a maintained controller, preferably one that implements the Gateway API.
```

The same route as an `HTTPRoute`:

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: orders
spec:
  parentRefs:
    - name: public-gateway
  hostnames: [api.example.com]
  rules:
    - matches:
        - path: { type: PathPrefix, value: /orders }
      backendRefs:
        - name: orders
          port: 80
```

## The whole request path

Put it together, and a request from a browser passes through several hops before your code runs:

![Browser to cloud load balancer to ingress controller in the cluster, then the orders Service, which forwards only to ready pods](services-ingress-request-path.svg)

Before all of these, the browser resolved `api.example.com` through public DNS. Each hop has its own timeouts, limits and failure modes, and knowing the chain tells you where to look:

- A **502 Bad Gateway** from the ingress controller usually means it reached no healthy backend, or the connection to the pod failed: the Service has no ready endpoints, or the pod closed the connection (for example while shutting down).
- A **504 Gateway Timeout** means a hop gave up waiting. Find which one: the load balancer, the ingress controller and the client each have their own timeout.
- **Connection refused** from inside the cluster usually means a Service with an empty EndpointSlice.

```warn header="Timeouts that disagree"
If the client waits 10 seconds, the ingress 60, and the application has no timeout at all, a slow request is abandoned by the client while the ingress and the pod keep working on it, and the user sees a timeout that the server logs never mention. Set timeouts deliberately, each hop slightly shorter than the one in front of it, and make the application's own deadline the shortest.
```

## Network policies

By default, every pod can open a connection to every other pod in the cluster. A **NetworkPolicy** restricts that, for example "only pods labeled `app: orders` may connect to the database pods on port 5432". Policies need a network plugin that enforces them (most production ones do; some local clusters don't), and once a pod is selected by any policy, everything not explicitly allowed is denied. They're an important layer of defense in depth, covered with the rest of network security in [Egress control](info:egress-control).

## Summary

- A Service selects pods by label; a controller lists the ready ones in EndpointSlices; DNS resolves the Service name to a virtual IP; kube-proxy's rules forward each connection to a ready pod.
- Balancing happens per connection. Long-lived connections (keep-alive, HTTP/2, gRPC) pin a client to one pod; balance per request on the client, through a proxy, or by limiting connection lifetime.
- ClusterIP is internal, NodePort opens a port on every node, LoadBalancer creates a cloud load balancer, and headless Services return pod IPs directly.
- An Ingress routes external HTTP by host and path through a shared controller that also terminates TLS. The Gateway API is its richer successor.
- Know the request path: 502s, 504s and refused connections each point to a different hop. Set timeouts deliberately at every hop.
- NetworkPolicies restrict which pods may talk to which, if the network plugin enforces them.
