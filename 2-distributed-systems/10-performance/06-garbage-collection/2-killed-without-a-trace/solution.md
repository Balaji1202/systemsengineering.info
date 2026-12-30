1. `-Xmx1g` lets the heap grow to the full container limit, and the JVM also needs memory outside the heap. Heap plus non-heap passes 1 GiB, and the kernel's out-of-memory killer sends `SIGKILL`: exit code 137 is 128 + 9. A killed process gets no chance to run any code, so there's no exception, no log line, and no heap dump. The JVM never reached *its own* limit, so it never threw `OutOfMemoryError`. The article reproduced exactly this with a 256 MB container and `-Xmx1g`.

2. The heap *after GC* is the live data. Between collections, the heap holds the live data *plus* garbage, and with `-Xmx1g` the collector is allowed to let it grow toward 1 GB before collecting. So the process's memory regularly reaches heap at its peak (up to 1 GB) plus metaspace, thread stacks (hundreds of threads at up to 1 MB of reserved stack each, of which only part is actually used), JIT code cache, and direct buffers used by network libraries. The kill happens at one of those peaks.

3. Set the heap explicitly below the limit, for example `-XX:MaxRAMPercentage=70` (about 717 MB) or `-Xmx700m`, and `-Xms` to the same value. That leaves room for non-heap memory, and the live 600 MB still fits with headroom for garbage. If heap usage then hits the new cap, you'll get an `OutOfMemoryError` with a stack trace and, with `-XX:+HeapDumpOnOutOfMemoryError` (writing to a mounted volume), a dump.

To verify:

- Run under production-like load with `-XX:NativeMemoryTracking=summary` and `jcmd <pid> VM.native_memory summary` to see how much the non-heap parts actually use.
- Watch the container's memory usage metric (the kernel's view, which is what the limit applies to) against the limit, not the JVM's heap metric.
- Count `OOMKilled` restarts after the change; they should be zero.

If the live heap really needs more than about 70% of the limit, the fix is a larger container limit, or a smaller live set, not a higher `-Xmx`.
