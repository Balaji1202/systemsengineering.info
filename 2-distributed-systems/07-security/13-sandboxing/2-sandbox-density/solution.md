1. Memory: (256 - 16) GB = 240 GB = 245,760 MB available; each VM needs 512 + 30 = 542 MB, so about **453** VMs. CPU: (64 - 4) vCPUs / 0.5 = **120** VMs, if every VM may use its full half vCPU at once. CPU is the limit: **120 per host**. (If most runs are idle waiting on I/O, you could overcommit CPU; that's a measurement, not an assumption.)

2. By Little's law (busy = arrival rate × time in system): 120 runs/s × 20 s = **2,400 concurrent sandboxes** at peak. 2,400 / 120 = **20 hosts**, before any headroom.

3. A warm pool of 20 percent adds 480 idle sandboxes, which still hold memory and count against the CPU limit if you reserve it: 2,880 / 120 = **24 hosts**. Ready sandboxes trade money for startup latency. Snapshot-restore can shrink the pool you need, and idle sandboxes could be packed more densely by CPU since they aren't running. [Capacity planning](info:capacity-planning) covers headroom for real traffic.
