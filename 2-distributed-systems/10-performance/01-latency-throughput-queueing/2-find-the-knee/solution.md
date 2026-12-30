Each request occupies a worker for a bit more than 10 ms (the article measured about 12.5 to 13 ms including HTTP on a laptop). With 8 workers, the most the server can complete is about `8 / 0.013 ≈ 615` requests per second. Latency should stay flat up to 8 clients and then grow in proportion to the number of clients.

Change one line:

```java
var workers = Executors.newFixedThreadPool(8);   // 8 worker threads
```

and the client counts to `{4, 8, 16, 32}`. A typical run on a 10-core laptop:

```
clients  throughput  mean latency  L = throughput x latency
      4     280 /s       14.3 ms       4.0
      8     576 /s       13.9 ms       8.0
     16     605 /s       26.6 ms      16.1
     32     630 /s       51.3 ms      32.3
```

Throughput doubles up to 8 clients and then stays near 600 per second, and latency doubles with each doubling of clients after that, as predicted. Doubling the worker threads doubled the capacity here because the "work" is a sleep, so the threads don't compete for anything. With CPU-bound work, more threads than cores wouldn't help.
