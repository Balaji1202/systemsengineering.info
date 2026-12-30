importance: 4

---

# How much memory do the top-k lists take?

The vocabulary has 50 million queries, averaging 30 bytes. You precompute the top 10 completions at every prefix up to 8 characters.

1. Estimate an upper bound on the number of prefixes, and the memory if each top-k entry is stored as a 4-byte index into the vocabulary array instead of a copy of the string.
2. Does the result still fit on one server? What would you cut first if it didn't?
