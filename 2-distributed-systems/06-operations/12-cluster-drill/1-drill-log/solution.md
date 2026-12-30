Your table depends on your run; here is what a good entry looks like, and the usual answers to the question.

| # | Hypothesis from the symptom | Confirmed with | Cause | Minutes |
|---|---|---|---|---|
| 6 | "New pod 0/1 ready, old ones fine: readiness fails on the new version" | `kubectl describe pod`: `Readiness probe failed ... statuscode: 404` | Probe path `/nope` | 3 |
| 7 | "Pods healthy, Service fails: no endpoints, so selector or readiness" | EndpointSlice empty; `--show-labels` shows `app=orders`, selector says `app=order` | Selector typo | 6 |

The entries worth writing down are the ones where the first hypothesis was wrong. Those show which symptoms you still confuse.

The breaks that usually take longest, and what would speed them up in production:

- **Break 7 (selector typo).** Nothing about the pods looks wrong, so people spend minutes in pod logs. Fix: an alert on "Service has zero ready endpoints" (kube-state-metrics exposes this), and a runbook line: "pods healthy but requests fail: check the EndpointSlice first".
- **Break 2's delayed fuse.** In production it would surface hours later, when an old pod restarts with the bad ConfigMap, and nobody connects it to the config change. Fix: versioned ConfigMaps or a config hash annotation, so a config change is a visible rollout in the deploy history.
- **Break 8 (liveness).** Restart counts rise slowly and the logs look normal, because the process isn't failing; the kubelet is killing it. Fix: alert on restart rate, and include `kubectl describe` (not only logs) in the crash runbook.

The general lesson: diagnosis time is dominated by where you look first. Runbooks and alerts that point at the right place (Events, EndpointSlices) save more time than faster typing.
