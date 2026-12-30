1. **No alert.** A single restart is noise. It shows on the dashboard; if it repeats, condition 2 catches it.

2. **Ticket, same day.** Users may not notice, because the other pods take the traffic, but repeated OOM kills mean the limit or the heap is wrong, or memory leaks, and it will get worse under load.

   ```
   increase(kube_pod_container_status_restarts_total{namespace="orders"}[30m]) >= 3
     and on (namespace, pod, container)
   kube_pod_container_status_last_terminated_reason{namespace="orders", reason="OOMKilled"} == 1
   ```

   `for: 5m`. The `and on (...)` joins the two series per container so it fires only when the restarts were OOM kills.

3. **No alert.** That's a rolling update working as designed (`maxUnavailable: 1`). This is exactly what the `for` clause on a replica alert is for.

4. **Ticket, urgent.** Half the capacity is gone; one more failure or a traffic peak and users will feel it. Probably unschedulable pods (no capacity, a bad node selector) or a stalled rollout. Some teams page on this during business hours only.

   ```
   kube_deployment_spec_replicas{deployment="orders"}
     - kube_deployment_status_replicas_available{deployment="orders"} > 0
   ```

   `for: 15m`, longer than any normal rollout.

5. **Ticket.** A steady climb is a leak or a cache without a bound. At 2% per hour it reaches the limit in about six hours, so it needs action today, but it's not an emergency at 3 a.m. if someone acts during the day. A "predict" alert expresses that directly:

   ```
   predict_linear(container_memory_working_set_bytes{namespace="orders", container="orders"}[6h], 12 * 3600)
     > on (namespace, pod, container)
   kube_pod_container_resource_limits{namespace="orders", container="orders", resource="memory"}
   ```

   `for: 30m`: fires when the trend says the limit will be crossed within 12 hours.

6. **Page.** This is a user-facing symptom and it's burning the error budget fast: at 2% errors against a 0.1% budget, the burn rate is 20, which uses a 30-day budget in about a day and a half. Page through the multiwindow burn-rate alert from [SLOs and error budgets](info:slos) rather than a raw threshold:

   ```
   (
     sum(rate(http_requests_total{code=~"5.."}[5m])) / sum(rate(http_requests_total[5m])) > 14.4 * 0.001
   and
     sum(rate(http_requests_total{code=~"5.."}[1h])) / sum(rate(http_requests_total[1h])) > 14.4 * 0.001
   )
   ```

   `for: 2m`. At a burn rate of 20, both windows are above the 14.4 threshold.

The pattern: only condition 6 pages, because only it is a symptom users feel. Conditions 2, 4, and 5 are causes that will *become* symptoms; tickets with runbooks make sure someone fixes them before they do.
