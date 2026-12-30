Build, load and roll forward. Edit `image:` in `orders.yaml`, then apply, so the file stays the source of truth:

```bash
docker build --build-arg GIT_SHA=4b7e2d0 -t orders:4b7e2d0 .
kind load docker-image orders:4b7e2d0 --name lab
kubectl apply -f orders.yaml
kubectl rollout status deployment/orders
```

`rollout status` reports each new replica becoming available, then `deployment "orders" successfully rolled out`. In another terminal, `kubectl get rs -w` shows a new ReplicaSet growing from 0 to 3 while the old one shrinks from 3 to 0, one pod at a time.

History and undo:

```bash
kubectl rollout history deployment/orders
kubectl rollout undo deployment/orders
kubectl get rs
```

The history lists two revisions. After the undo, `kubectl get rs` shows the *old* ReplicaSet back at 3 and the new one at 0. Calling `/version` through a port-forward shows `3f9a1c2` again.

Why it's fast: a Deployment doesn't delete the old ReplicaSet after a rollout; it scales it to 0 and keeps it (up to `revisionHistoryLimit`, 10 by default). Undoing is just another rolling update that scales the old ReplicaSet back up. No build, no new objects.

One caveat: the undo changed the cluster but not `orders.yaml`, which still says `4b7e2d0`. Put the old tag back in the file (or revert the commit), or the next `apply` will roll forward again. In an emergency, undo first and fix the file right after.
