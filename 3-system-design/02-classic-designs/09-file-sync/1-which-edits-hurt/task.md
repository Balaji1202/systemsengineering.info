importance: 4

---

# Which edits hurt fixed-size chunks?

Fixed-size chunking re-uploaded every chunk after an insertion near the start. Is it always that bad?

Copy `Chunking.java` from the article and change `main` to measure three other edits on the same 100 MiB file:

1. Delete 100 bytes in the middle.
2. Append 1 KiB at the end.
3. Overwrite 10 bytes in place at offset 1,000 (same length, no shift).

Predict the number of chunks to upload for each chunker first, then run it. Which kinds of real files get edited in which way?
