**Batch before rendering, per user and category.** Likes go to a separate **aggregation step** between intake and the channel lanes; transactional categories bypass it entirely, so codes and order updates are untouched.

**State:** per `(user, category)`, a small pending bucket:

```text
pending:{user_id}:likes  -> {first_at, count, sample_actors: ["Maya", "Leo"], post_ids: [...]}
```

Kept in Redis (or a table). Each like event updates the bucket: increment `count`, keep the first few actor names. The idempotency key of each like event (`like:{post}:{actor}`) is recorded in the bucket's set of seen keys, so a redelivered event doesn't count twice.

**Flushing:** when the first event creates a bucket, schedule a flush for `first_at + 30 min` (a row in the `scheduled` table, or a delayed queue). The flush renders "Maya and 12 others liked your post", enqueues **one** promotional-lane message with the idempotency key `likes:{user}:{window_start}`, and deletes the bucket. A user who opened the app in the meantime and saw the likes in the inbox can have the flush skipped.

**Crashes:** the bucket lives outside the process, so a crashed aggregator loses nothing; the scheduled flush still fires. If the flush job crashes after enqueueing but before deleting the bucket, it runs again and enqueues the same window's message with the **same idempotency key**, which the delivery table drops. The worst case is a delayed batch, never a duplicate or a lost one.

This is the general shape for any noisy category: aggregate by key in a window, flush on a timer, idempotency key per window. The [news feed](info:news-feed) faces the same "many small events, one view" problem.
