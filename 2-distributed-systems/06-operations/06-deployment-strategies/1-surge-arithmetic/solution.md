1. At most 6 + 2 = **8** pods exist at once; at least 6 − 1 = **5** are ready.
2. The simulation agrees:

```bash
java RollingUpdate.java 6 2 1
```

```
 0  start            old 6  new 0 (+0 starting)  ready 6  total 6
 1  create 2 new     old 6  new 0 (+2 starting)  ready 6  total 8
 2  delete 1 old     old 5  new 0 (+2 starting)  ready 5  total 7
 3  new pods ready   old 5  new 2 (+0 starting)  ready 7  total 7
 4  create 1 new     old 5  new 2 (+1 starting)  ready 7  total 8
 5  delete 2 old     old 3  new 2 (+1 starting)  ready 5  total 6
 6  new pods ready   old 3  new 3 (+0 starting)  ready 6  total 6
 7  create 2 new     old 3  new 3 (+2 starting)  ready 6  total 8
 8  delete 1 old     old 2  new 3 (+2 starting)  ready 5  total 7
 9  new pods ready   old 2  new 5 (+0 starting)  ready 7  total 7
10  create 1 new     old 2  new 5 (+1 starting)  ready 7  total 8
11  delete 2 old     old 0  new 5 (+1 starting)  ready 5  total 6
12  new pods ready   old 0  new 6 (+0 starting)  ready 6  total 6
```

The "total" column peaks at 8 and "ready" never goes below 5. Notice the controller deletes an old pod *while* new ones are still starting: `maxUnavailable: 1` allows it, and it makes the rollout faster.

3. It's safe only with no margin at all: 5 ready pods is exactly the peak need, so any pod that's slow or fails during the rollout pushes the service below capacity. At peak, use `maxUnavailable: 0` (the ready count then never drops below 6) and keep `maxSurge: 2` for speed. The cluster must have room for two extra pods.
