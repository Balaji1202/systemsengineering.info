1. **An event loop or virtual threads.** Almost all of the 50,000 connections are idle at any moment. A platform thread per connection would reserve gigabytes of stack address space and keep the scheduler busy for nothing; [the C10k problem](info:c10k) measures this. The relay work per message is tiny, so nothing blocks the loop for long.

2. **A bounded pool of platform threads**, sized to the cores, behind whatever accepts the requests. Resizing is CPU work: on an event loop it would freeze every other request, and on unbounded virtual threads a burst of uploads would take every carrier. The bounded pool (with a bounded queue) caps how much CPU images can take.

3. **Separate processes, better still containers or sandboxes**, with limits on CPU, memory and time. The code is untrusted: a crash, an infinite loop or a malicious query must not be able to touch your service's memory or other customers' data. Threads share memory, so they offer no isolation at all.

4. **Virtual threads.** The handlers mostly wait on I/O, and blocking JDBC code works naturally on virtual threads. Bound the scarce resource explicitly instead: the database connection pool, not the number of threads.
