importance: 3

---

# Is the relay healthy?

Write the SQL query that returns the age in seconds of the oldest unpublished outbox row (0 if there is none), and the alert you'd put on it. Then say what each of these situations would look like in that number:

1. The relay process is down.
2. Kafka is unreachable.
3. Traffic doubles and the relay keeps up.
4. A relay is stuck holding a lock on a batch it never commits.
