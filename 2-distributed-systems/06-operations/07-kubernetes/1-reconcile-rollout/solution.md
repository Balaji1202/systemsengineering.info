```java
import java.util.ArrayList;
import java.util.List;

public class RolloutLoop {
    record Pod(String name, String version) {
        @Override public String toString() { return name + ":" + version; }
    }

    static final int DESIRED = 3;
    static String desiredVersion = "v1";
    static final List<Pod> running = new ArrayList<>();
    static int nextId = 1;

    // One action per tick, like a real controller: observe, compare, act once.
    static void reconcile(int t) {
        long current = running.stream().filter(p -> p.version().equals(desiredVersion)).count();
        if (running.size() < DESIRED || (current < DESIRED && running.size() < DESIRED + 1)) {
            var pod = new Pod("orders-" + nextId++, desiredVersion);   // surge by at most one
            running.add(pod);
            System.out.printf("t=%d: created %s (%s)   %s%n", t, pod.name(), pod.version(), running);
        } else if (running.size() > DESIRED) {
            var old = running.stream().filter(p -> !p.version().equals(desiredVersion)).findFirst()
                    .orElse(running.getLast());
            running.remove(old);
            System.out.printf("t=%d: deleted %s (%s)   %s%n", t, old.name(), old.version(), running);
        }
    }

    public static void main(String[] args) {
        for (int t = 0; t <= 9; t++) {
            if (t == 3) {
                desiredVersion = "v2";
                System.out.println("t=3: someone changes the image to v2");
            }
            reconcile(t);
        }
    }
}
```

```
t=0: created orders-1 (v1)   [orders-1:v1]
t=1: created orders-2 (v1)   [orders-1:v1, orders-2:v1]
t=2: created orders-3 (v1)   [orders-1:v1, orders-2:v1, orders-3:v1]
t=3: someone changes the image to v2
t=3: created orders-4 (v2)   [orders-1:v1, orders-2:v1, orders-3:v1, orders-4:v2]
t=4: deleted orders-1 (v1)   [orders-2:v1, orders-3:v1, orders-4:v2]
t=5: created orders-5 (v2)   [orders-2:v1, orders-3:v1, orders-4:v2, orders-5:v2]
t=6: deleted orders-2 (v1)   [orders-3:v1, orders-4:v2, orders-5:v2]
t=7: created orders-6 (v2)   [orders-3:v1, orders-4:v2, orders-5:v2, orders-6:v2]
t=8: deleted orders-3 (v1)   [orders-4:v2, orders-5:v2, orders-6:v2]
```

The controller has two rules: if there are too few pods, or too few of the desired version and room for one more, create one of the desired version; if there are too many, delete one, preferring the wrong version. Nothing mentions a rollout, yet changing the desired version produces exactly the `maxSurge: 1, maxUnavailable: 0` sequence from [Deployment strategies](info:deployment-strategies). The same two rules also heal crashes at any point, during a rollout or not.

This model treats a created pod as immediately ready. The real Deployment controller waits for readiness before counting a new pod as available, which is why a broken readiness probe stalls a rollout instead of completing it.
