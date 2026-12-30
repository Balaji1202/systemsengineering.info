importance: 3

---

# Roll forward, roll back

On a local kind cluster with the article's `orders.yaml` applied:

1. Build a second image `orders:4b7e2d0` (change anything visible, for example the JSON's `service` field), load it into kind, and update the Deployment to use it. Watch the rollout.
2. Show the Deployment's rollout history, then undo the rollout.
3. Explain, in terms of ReplicaSets, why the undo was fast.
