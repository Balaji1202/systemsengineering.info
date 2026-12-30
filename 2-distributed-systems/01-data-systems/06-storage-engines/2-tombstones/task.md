importance: 4

---

# Why tombstones?

1. Why can't an LSM engine delete a key by simply removing it from the memtable?
2. An engine has three SSTables. A compaction merges only the two newest. Can it drop a tombstone it finds in them?
3. A service uses a Cassandra table as a job queue: insert a job, read the oldest job, delete it. Over a few weeks, "read the oldest job" gets slower and slower. Why?
