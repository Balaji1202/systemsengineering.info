| Bug the harness misses | Why | What would catch it |
|---|---|---|
| Stale reads (a deposed leader or a follower answering reads) | The observer only watches applied log entries; reads that don't go through the log are invisible | Record client operations with invoke and complete times and check the history for linearizability ([Jepsen](info:jepsen)) |
| Losing data on a real crash (no `fsync`, torn writes) | "Crash" keeps persistent fields perfectly; the simulated disk never lies | A real storage layer plus faults that drop unflushed writes or cut a record in half ([persistence and snapshots](info:persistence-snapshots)) |
| Races inside a node (timer thread versus message handler) | Everything runs on one thread | Test the real, threaded server too; thread dumps; stress tests |
| Liveness problems (the cluster never elects a leader, or a follower never catches up) | Safety checks pass when nothing happens at all | Assert progress: a leader within N seconds after healing, all replicas caught up after settling |
| Bugs in the real network layer (serialization, timeouts, connection reuse) | Messages are passed as Java objects | Integration tests over real sockets |
| Clock problems | Virtual time is perfect | Faults that skew or jump a node's timers |
| Rare interleavings | Random faults may never produce them | Targeted deterministic tests and model checking ([Raft safety](info:raft-safety)) |

The general lesson: a harness proves only what it checks, in the situations it creates. Write down both lists next to your test results.
