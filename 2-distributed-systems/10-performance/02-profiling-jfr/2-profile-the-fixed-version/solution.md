A typical run on the 10-core laptop served about 32,000 requests per second during the recording:

```
$ jfr view hot-methods fixed.jfr
Method                                                     Samples Percent
---------------------------------------------------------- ------- -------
java.util.Arrays.copyOf(Object[], int)                         687  32.22%
java.util.TimSort.mergeHi(int, int, int, int)                  472  22.14%
java.util.TimSort.binarySort(Object[], int, int, int, ...)     376  17.64%
java.util.TimSort.mergeLo(int, int, int, int)                  288  13.51%

$ java ProfileByLine.java fixed.jfr Search
samples 2132, in Search 97.6%, regex (inclusive) 0.0%
  56.4%  Search.handle:61
  32.2%  Search.handle:56
   2.1%  Search.appendLine:79
   1.7%  Search.appendLine:78
```

1. **The sort** (line 61) is now the biggest item: about 670 matching products are sorted to keep the first 100. The sort key doesn't depend on the request, so the order doesn't either: sort the products **once at startup**, and the handler can filter in that order and stop after 100 matches. That's the same move as the article's fixes, from per request to per process. Tried on the same laptop, it returned identical output for 109 test queries and took the handler from about 31 µs to 2.8 µs per call. Throughput rose from about 36,000 to 45,000 requests per second (two runs each), much less than ten times, because the handler had become a small part of each request.

2. **2,132 samples instead of 3,998**, while serving 14 times as many requests. JFR's execution samples only cover threads running Java code. Most of the time now goes to things the sampler doesn't count: socket reads and writes in native code and the kernel, and waiting. The profile is still accurate about the Java code, but the Java code is no longer where the time goes. Look at the sample count before you trust a percentage, as the article's last section says.

3. Line 56 is the tricky one. It's `hits.add(p)`, and JFR attributes a third of the samples to `Arrays.copyOf`, which `ArrayList` calls when it grows. Growing a list to 670 items copies far fewer elements than a sort does, so the number is suspicious. **Test it directly**: presizing the list (`new ArrayList<>(PRODUCTS.size())`) measured 31.5–35.1 µs per call against 31.1–31.2 µs without it, two runs each. No improvement, so that attribution was wrong. When the JIT inlines code, the line numbers in samples are approximate. The profile tells you where to look; a measurement tells you whether you were right.
