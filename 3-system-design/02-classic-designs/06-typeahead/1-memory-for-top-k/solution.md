**Number of prefixes.** Each query has at most 8 prefixes (its first 1, 2, ..., 8 characters). So 50 million queries produce at most 50M × 8 = **400 million prefixes**. In reality far fewer, because queries share prefixes: everything starting with "how to" shares the first six. The upper bound is what we size for.

**Memory.**

| Part | Size |
|---|---|
| Vocabulary strings | 50M × 30 B = 1.5 GB |
| Top-k lists | 400M prefixes × 10 entries × 4 B = **16 GB** (upper bound) |
| Prefix keys themselves | shared in a trie or FST; a few GB at most |

Storing indexes instead of strings is what makes this work: copying 30-byte strings into every list would cost 400M × 10 × 30 B = 120 GB.

**Does it fit?** 16 to 20 GB as an upper bound fits in a server with 64 GB of memory, and the real number is much lower because of shared prefixes. It's worth measuring from a real build rather than guessing further.

**What to cut first if it doesn't:**

1. **Prune deep prefixes with few completions.** A prefix with 3 completions doesn't need a stored list; compute it by scanning at query time, which is cheap when the range is tiny. Store lists only for prefixes whose range holds more than, say, 50 terms. That removes the majority of deep nodes.
2. **Lower the depth.** At 6 characters instead of 8, the long prefixes are handled by the scan above.
3. **Drop rare queries** from the vocabulary: a query searched by fewer than N unique users per month never makes a top 10 anyway.
4. Only then **shard by prefix range** across servers.
