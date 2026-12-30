```java
public class UslFit {
    public static void main(String[] args) {
        int[] n = {2, 4, 8, 16, 32, 64};                       // pool sizes
        double[] x = {7195, 11425, 10387, 6526, 5376, 5388};   // measured queries per second
        double best = Double.MAX_VALUE, bl = 0, ba = 0, bb = 0;
        for (double lambda = 1000; lambda <= 8000; lambda += 25)
            for (double alpha = 0; alpha <= 1; alpha += 0.005)
                for (double beta = 0; beta <= 0.05; beta += 0.0005) {
                    double err = 0;
                    for (int i = 0; i < n.length; i++) {
                        double rel = (usl(n[i], lambda, alpha, beta) - x[i]) / x[i];
                        err += rel * rel;                          // relative squared error
                    }
                    if (err < best) { best = err; bl = lambda; ba = alpha; bb = beta; }
                }
        System.out.printf("lambda %.0f/s  alpha %.3f  beta %.4f%n", bl, ba, bb);
        System.out.printf("predicted peak at N = %.1f%n", Math.sqrt((1 - ba) / bb));
        for (int i = 0; i < n.length; i++)
            System.out.printf("N %2d  measured %6.0f  model %6.0f%n", n[i], x[i], usl(n[i], bl, ba, bb));
    }

    static double usl(double n, double lambda, double alpha, double beta) {
        return lambda * n / (1 + alpha * (n - 1) + beta * n * (n - 1));
    }
}
```

```
lambda 6425/s  alpha 0.600  beta 0.0140
predicted peak at N = 5.3
N  2  measured   7195  model   7893
N  4  measured  11425  model   8659
N  8  measured  10387  model   8590
N 16  measured   6526  model   7695
N 32  measured   5376  model   6140
N 64  measured   5388  model   4317
```

The predicted peak, about 5, agrees with the measurement (the best pool sizes were 4 and 8). But the fit is rough: the model is off by up to 25%, and it's too flat at the peak. Two reasons. The measured curve has a sharper peak than the USL's smooth shape allows. And it flattens at 32 to 64 instead of continuing to fall, because past a point the extra connections just wait inside Postgres instead of adding work.

That's the honest way to use the USL: as a sanity check on where the peak is and whether throughput will fall past it, not as an exact predictor. More measured points, especially at small N (1, 2, 3, 4, 6), would pin the peak down better.
