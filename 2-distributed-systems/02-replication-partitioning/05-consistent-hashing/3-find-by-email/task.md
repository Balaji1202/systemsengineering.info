importance: 3

---

# Find a user by email

Users are partitioned by hash of `user_id` across 16 shards. Login needs "find the user with this email", about 500 times a second, and email must be unique.

Compare three designs: a local index on email in every shard, a global index, and a separate lookup table. Which would you choose?
