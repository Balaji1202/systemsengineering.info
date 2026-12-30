2,000 usable addresses need at least 2,005 in total, so a `/21` (2,048) is the smallest block that fits. Leaving a spare bit costs nothing in a `/16`, so we use `/20` subnets (4,091 usable), which also leaves room to add zones or tiers.

Add this `main` to `Cidr.java` (replacing the old one):

```java
public static void main(String[] args) {
    String[] envs = {"dev", "staging", "prod"};
    String[] tiers = {"public", "app", "data"};
    var all = new java.util.ArrayList<Cidr>();

    var envBlocks = parse("10.20.0.0/14").split(16);          // 10.20, 10.21, 10.22, 10.23
    for (int e = 0; e < envs.length; e++) {
        var subnets = envBlocks.get(e).split(20);             // sixteen /20s per environment
        for (int t = 0; t < tiers.length; t++) {
            for (int zone = 0; zone < 3; zone++) {
                var subnet = subnets.get(t * 3 + zone);
                all.add(subnet);
                System.out.printf("%-8s %-7s zone %d  %-15s %d usable%n",
                        envs[e], tiers[t], zone, subnet, subnet.size() - 5);
            }
        }
    }

    for (int i = 0; i < all.size(); i++) {
        for (int j = i + 1; j < all.size(); j++) {
            if (all.get(i).overlaps(all.get(j))) {
                throw new IllegalStateException(all.get(i) + " overlaps " + all.get(j));
            }
        }
    }
    System.out.println(all.size() + " subnets, no overlaps");
}
```

The output starts and ends like this:

```
dev      public  zone 0  10.20.0.0/20    4091 usable
dev      public  zone 1  10.20.16.0/20   4091 usable
dev      public  zone 2  10.20.32.0/20   4091 usable
dev      app     zone 0  10.20.48.0/20   4091 usable
...
prod     data    zone 2  10.22.128.0/20  4091 usable
27 subnets, no overlaps
```

`10.23.0.0/16` stays free for a future environment, and each `/16` still has seven unused `/20`s. Write the plan down somewhere shared, so the next team that creates a VPC doesn't pick `10.20.0.0/16` too.
