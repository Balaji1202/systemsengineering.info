importance: 4

---

# Watch a key move

Write a program that:

1. creates a topic with 6 partitions,
2. sends one record with key `user0` and prints the partition it went to,
3. increases the topic to 12 partitions with `Admin.createPartitions`,
4. sends another record with key `user0` and prints its partition.

Explain the result, and what a consumer of this topic might see for `user0` around the change.

Hint: the producer caches topic metadata. Set `metadata.max.age.ms` low so it notices the new partitions.
