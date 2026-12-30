importance: 4

---

# Two workers, one group

Publish 10 jobs to a stream, then start two workers in the same consumer group, each on its own virtual thread and its own connection. Each worker takes one message at a time, "sends the email" by sleeping, acknowledges it, and prints what it did. Make `worker-b` three times slower than `worker-a` (300 ms per job against 100 ms), and stop each worker when nothing new arrives for half a second.

Before you run it, predict how the jobs will be split between the workers and in what order the emails will go out.
