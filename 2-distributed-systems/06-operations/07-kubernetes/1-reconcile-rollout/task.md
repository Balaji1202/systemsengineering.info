importance: 4

---

# A rollout as a control loop

Extend the article's `Reconcile` program into `RolloutLoop.java`, where each pod has a version. The desired state is 3 pods of a desired version. At `t=3`, the desired version changes from `v1` to `v2`.

Write the controller so that, like a real one, it takes **one action per tick**, and it never has fewer than 3 pods or more than 4. Print every action and the list of pods. Don't write any code that says "now do a rolling update": the rollout should emerge from comparing actual and desired state.
