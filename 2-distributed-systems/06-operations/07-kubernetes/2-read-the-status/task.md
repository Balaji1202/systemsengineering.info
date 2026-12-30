importance: 5

---

# Read the status

For each situation, name the most likely cause and the next command you'd run.

1. ```
   NAME                      READY   STATUS             RESTARTS      AGE
   orders-7d9c6b5f4d-2xkqp   0/1     CrashLoopBackOff   5 (40s ago)   4m
   ```
2. ```
   NAME                      READY   STATUS    RESTARTS   AGE
   orders-7d9c6b5f4d-8hj2m   0/1     Pending   0          6m
   ```
3. All three pods show `1/1 Running`, but `curl http://orders` from another pod fails to connect. `kubectl get endpointslices -l kubernetes.io/service-name=orders` shows the Service's EndpointSlice with no addresses. (An EndpointSlice is the list of ready pod addresses that Kubernetes keeps for a Service; [Services, DNS and Ingress](info:services-ingress) looks at it closely.)
4. A pod shows `1/1 Running` with `RESTARTS 7`, and `kubectl describe pod` shows `Last State: Terminated, Reason: OOMKilled, Exit Code: 137`.
