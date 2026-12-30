1. The orders service's `HttpClient` opened one connection (or a few) to the payments Service and reuses it. kube-proxy chose a pod when that connection opened, and every request since has gone to the same pod. Scaling to 12 pods added pods that no existing connection points to, so they got nothing.

2. Retire the connection periodically, so that a new connection, and a new pod choice, happens every so often. Replace the two loops in `main` with:

```java
Map<String, Integer> served = new TreeMap<>();
HttpClient client = HttpClient.newHttpClient();
for (int i = 0; i < 300; i++) {
    if (i > 0 && i % 25 == 0) {          // retire the connection after 25 requests
        client.close();
        client = HttpClient.newHttpClient();
    }
    served.merge(call(client, uri), 1, Integer::sum);
}
client.close();
System.out.println("rotating every 25 requests: " + served);
```

```
rotating every 25 requests: {orders-a=100, orders-b=100, orders-c=100}
```

Twenty-four of every 25 requests still reuse a warm connection; the rotation costs one connection setup per 25 requests. In a real service you'd rotate by age (every few minutes) rather than count, and you'd keep a pool of several connections rather than one. Many HTTP client libraries and servers have a setting for maximum connection lifetime or maximum requests per connection that does exactly this.

3. Fixes outside the caller:
   - The payments server closes connections after a maximum age or number of requests (for HTTP/1.1, by sending `Connection: close`; for HTTP/2, a `GOAWAY` frame). Clients reconnect and are spread again.
   - Put a request-level proxy between them: a service mesh sidecar, or route the calls through a proxy that balances per request.
