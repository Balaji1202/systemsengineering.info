importance: 4

---

# What's committed?

S1 is the leader of term 4 in a five-node cluster. Its log has terms `1 1 2 2 4` (indexes 1 to 5). Its `matchIndex` for the followers is: S2 = 5, S3 = 4, S4 = 3, S5 = 1.

1. Up to which index can S1 commit right now?
2. Now say S1's log is `1 1 2 2` (no entry from term 4 yet), and `matchIndex` is S2 = 4, S3 = 4, S4 = 1, S5 = 1. What can S1 commit, and what should it do about it?
