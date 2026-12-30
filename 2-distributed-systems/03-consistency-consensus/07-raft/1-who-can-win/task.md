importance: 5

---

# Who can win?

A five-node cluster's leader has crashed. The other four nodes have these logs (each number is the term of the entry at that index, starting at index 1):

```
S2: 1 1 2 3 3
S3: 1 1 2 3
S4: 1 1 2 2 2 2
S5: 1 1
```

Entries 1 to 4 were committed. Assume everyone is in term 3 and nobody has voted in term 4. For each node, say whether it can win an election in term 4, and with whose votes.
