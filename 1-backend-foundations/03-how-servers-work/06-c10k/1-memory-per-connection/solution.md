With the numbers from the article (yours will differ):

| Design | Growth for 10,000 connections | Per connection |
|---|---|---|
| Platform threads | 783 − 43 = 740 MB | about 74 KB |
| Virtual threads | 341 − 73 = 268 MB | about 27 KB |
| NIO selector | 63 − 43 = 20 MB | about 2 KB |

With 1 GB (1,024 MB) available for connections:

- **Platform threads**: 1,024 MB / 74 KB ≈ 14,000 connections, and in practice fewer: 14,000 threads also strain the scheduler, and active connections use more of each stack.
- **Virtual threads**: 1,024 MB / 27 KB ≈ 39,000. Shrinking per-connection buffers (a smaller copy buffer than `transferTo`'s 16 KB) would raise it.
- **Selector**: 1,024 MB / 2 KB ≈ 500,000 in theory. Long before that you hit other limits.

To actually get there you'd also need:

- a file descriptor limit above the target, plus headroom (`ulimit -n`, `LimitNOFILE` in systemd, or the container runtime's setting),
- a large enough listen backlog (`somaxconn` and the `ServerSocket` backlog argument) to absorb reconnect bursts,
- enough heap (`-Xmx`) for the per-connection objects, which live on the heap,
- kernel socket buffer memory, which the JVM's numbers don't show (`ss -tm`),
- and a load test with **active** connections, because idle numbers are a lower bound.
