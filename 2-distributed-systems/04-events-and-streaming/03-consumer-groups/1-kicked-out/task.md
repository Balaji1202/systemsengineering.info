importance: 4

---

# Kicked out of the group

Write a consumer that takes 10 seconds to process each record, with `max.poll.records=1` and `max.poll.interval.ms=5000`. Run it in the same group as a normal, fast consumer, on a topic with 2 partitions and a few hundred records. Print partition assignments with a `ConsumerRebalanceListener` (implement `onPartitionsAssigned`, `onPartitionsRevoked` and `onPartitionsLost`), and catch the exception from `commitSync()`.

What happens to the slow consumer, to its commit, and to the record it was working on? How would you fix a real consumer that behaves like this?
