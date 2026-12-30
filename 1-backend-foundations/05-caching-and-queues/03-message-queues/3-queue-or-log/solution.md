1. **Queue.** Each photo is a task to do once; nobody needs the message afterwards.
2. **Log.** Three independent consumers each need every event, at their own pace; with a log, each is a consumer group, and adding a fourth later doesn't change the producer.
3. **Queue.** One task per message, done once, and nothing to replay. A reset email that arrives an hour late is useless, so give the messages a short lifetime.
4. **Log**, kept long enough to cover the data. Replaying the history from the beginning into the new index is exactly what a log allows and a queue can't (its messages were deleted when consumed).

Real systems often use both: a log for business events, and queues for the tasks that each consumer derives from them.
