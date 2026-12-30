```java
import java.util.*;

// Times CsvExport.toCsv: 2 warm-up seconds, then 5 one-second iterations. Prints the mean in microseconds.
// Variant "B" exports 510 orders instead of 500: a 2% regression in work.
public class TimeBench {
    static int sink;

    public static void main(String[] args) {
        List<CsvExport.Order> orders = new ArrayList<>(CsvExport.ORDERS);
        if (args[0].equals("B")) orders.addAll(CsvExport.ORDERS.subList(0, 10));
        for (int i = 0; i < 2; i++) iteration(orders);
        double sum = 0;
        for (int i = 0; i < 5; i++) sum += iteration(orders);
        System.out.printf("%.3f%n", sum / 5);
    }

    static double iteration(List<CsvExport.Order> orders) {
        long start = System.nanoTime(), end = start + 1_000_000_000L, calls = 0;
        while (System.nanoTime() < end) {
            sink += CsvExport.toCsv(orders).length();      // use the result
            calls++;
        }
        return (System.nanoTime() - start) / 1e3 / calls;
    }
}
```

The interleaved launches, in a shell:

```bash
rm -f runs.txt
for i in 1 2 3 4 5 6 7 8; do
  for v in A A2 B; do
    arg=$v; [ $v = A2 ] && arg=A
    echo "$v $(java -cp out TimeBench $arg)" >> runs.txt
  done
done
java Compare.java runs.txt A A2
java Compare.java runs.txt A B
```

On a shared 10-core laptop:

```
A: mean 6.908, sd 0.129 (cv 1.9%)
A2: mean 6.915, sd 0.143 (cv 2.1%)
difference +0.11%, p = 0.9117
A: mean 6.908, sd 0.129 (cv 1.9%)
B: mean 7.083, sd 0.131 (cv 1.8%)
difference +2.54%, p = 0.0173
```

Your numbers will differ. What to look at:

- **The A/A result** should show a small difference and a large p-value. If A against A2 comes out "significant", something systematic differs between the runs (thermal throttling building up, another process starting), and you can't trust A/B results until you fix it.
- **The coefficient of variation** (cv) is your noise floor. With a cv near 2% and 8 runs per side, a 2.5% change is detectable at about p = 0.02. To catch 1% changes reliably, you need more runs or a quieter machine (no other work, fixed CPU frequency).
- **Interleaving** is what makes this fair: if you ran all A first and then all B, a slow drift (a laptop heating up) would look like a regression.
