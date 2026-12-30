```java
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Random;

public class LatencyReport {
    public static void main(String[] args) throws IOException {
        Path log = Path.of("access.log");
        if (!Files.exists(log)) generate(log);

        double[] ms = Files.lines(log)
                .mapToDouble(line -> Double.parseDouble(line.substring(line.lastIndexOf(' ') + 1)))
                .sorted()
                .toArray();
        double mean = java.util.Arrays.stream(ms).average().orElse(0);
        System.out.printf("count %d, mean %.0f ms, p50 %.0f, p95 %.0f, p99 %.0f, max %.0f%n",
                ms.length, mean, percentile(ms, 50), percentile(ms, 95), percentile(ms, 99), ms[ms.length - 1]);
    }

    static double percentile(double[] sorted, double p) {
        int rank = (int) Math.ceil(p / 100 * sorted.length);
        return sorted[Math.max(0, rank - 1)];
    }

    static void generate(Path log) throws IOException {
        Random rnd = new Random(1);
        List<String> lines = new ArrayList<>();
        for (int i = 0; i < 10_000; i++) {
            int latency = rnd.nextDouble() < 0.98 ? 20 + rnd.nextInt(61) : 500 + rnd.nextInt(1501);
            lines.add("2026-12-01T10:00:00.000Z GET /orders/" + i + " 200 " + latency);
        }
        Files.write(log, lines);
    }
}
```

```
count 10000, mean 74 ms, p50 51, p95 79, p99 1236, max 1989
```

The mean (74 ms) sits between the two populations and describes nobody: a typical request takes about 51 ms, and the slowest 2% take seconds. The mean hides both facts. Put p50 and p99 on the dashboard (p95 too if you like); p99 is the one that shows the 2% problem.
