The heart of `JobQueue.java` is the worker loop. Each claim, the 20 ms of "work", and the update run in one transaction, so the row lock is held until `commit`:

```java
static final String CLAIM = """
        SELECT id FROM jobs
        WHERE status = 'ready'
        ORDER BY id
        LIMIT 1
        FOR UPDATE SKIP LOCKED""";

// Claims and finishes jobs until none are left; returns the ids it processed.
static List<Long> worker(String name) throws Exception {
    var done = new ArrayList<Long>();
    try (var c = connect()) {
        c.setAutoCommit(false);
        while (true) {
            long id;
            try (var rs = c.createStatement().executeQuery(CLAIM)) {
                if (!rs.next()) {
                    c.commit();
                    return done;
                }
                id = rs.getLong(1);
            }
            Thread.sleep(20);                       // "process" the job while holding its row lock
            try (var ps = c.prepareStatement(
                    "UPDATE jobs SET status = 'done', done_by = ? WHERE id = ?")) {
                ps.setString(1, name);
                ps.setLong(2, id);
                ps.executeUpdate();
            }
            c.commit();                             // releases the lock
            done.add(id);
        }
    }
}
```

`main` creates the table (`id`, `status`, `done_by`), inserts 20 jobs, runs `worker` four times on a virtual-thread executor, and prints each worker's list, the total, the number of distinct ids, and the elapsed time. If a worker crashed mid-job here, its connection would drop, its transaction would roll back, and the job would be `ready` again; [A reliable job worker](info:job-worker) explains why real workers use a lease instead of holding the lock for the whole job.

Typical runs, first with `SKIP LOCKED`, then without:

```
worker-1 processed [3, 6, 11, 14, 19]
worker-2 processed [4, 8, 12, 16, 20]
worker-3 processed [1, 5, 9, 15, 18]
worker-4 processed [2, 7, 10, 13, 17]
jobs processed: 20, distinct: 20, in 169 ms
```

```
worker-1 processed [1, 3, 7, 9, 13, 15, 17, 19]
worker-2 processed [5]
worker-3 processed [2, 4, 6, 11, 16, 20]
worker-4 processed [8, 10, 12, 14, 18]
jobs processed: 20, distinct: 20, in 616 ms
```

Still no duplicates and nothing skipped, but about three to four times slower, and the work is spread unevenly.

Without `SKIP LOCKED`, all four workers try to lock the *same* first ready job. One gets it; the other three wait on its row lock. When the winner commits, the job's status is `done`. At Read Committed, a waiting `FOR UPDATE` then re-checks the row against the `WHERE` clause using its latest version, sees it no longer matches, and moves on to the next row, where it again collides with the other waiters. The result is correct, but workers mostly queue behind each other instead of working in parallel. With 20 ms jobs that's 616 ms instead of 169 ms; with longer jobs, the queue processes about one job at a time no matter how many workers you add.

`SKIP LOCKED` lets each worker pass over rows others have locked, so four workers really run four jobs at once. It's meant exactly for queue-like tables where any available row will do; don't use it where you need *that particular* row, since it silently returns nothing instead of waiting.
