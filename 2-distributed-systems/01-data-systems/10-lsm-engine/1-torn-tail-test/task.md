importance: 5

---

# Torn tail test

A crash can stop an append at any byte. Write `TornTailTest.java` that writes 20 records to a fresh database (with a memtable big enough that nothing is flushed), copies the WAL, and then, for **every** possible length from 0 to the full size, reopens a database from a WAL cut at that length. Check that each reopened database contains exactly the records that were complete before the cut, and nothing else.
