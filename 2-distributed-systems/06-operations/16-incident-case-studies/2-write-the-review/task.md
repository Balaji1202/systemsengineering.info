importance: 5

---

# Write the review

Here are an on-call engineer's notes from an incident. Turn them into a blameless incident review with the six sections from the article.

> 09:12 deployed orders 7c1e (new "order notes" feature, migration adds orders.notes text).
> 09:40 support says some customers see "something went wrong" on order history.
> 09:47 I'm paged? No, no alert fired. Support pinged me directly.
> 09:55 logs: `column "notes" does not exist` on some pods, about a third of requests.
> 10:02 kubectl get pods: 2 pods still on old ReplicaSet? No, they're new pods but the migration... ran on the replica? Checked: the read-only replica hasn't caught up, replication lag 40 min because of a large reporting query.
> 10:10 rolled back the deploy. Errors stop.
> 10:30 killed the reporting query, lag back to 0 by 10:52.
> 11:05 redeployed 7c1e, fine.
