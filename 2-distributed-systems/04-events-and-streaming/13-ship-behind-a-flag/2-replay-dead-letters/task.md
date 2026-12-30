importance: 4

---

# Replay the dead letters

Run the dead-letter example from the article (topic `invoice-requests-...`, three requests, one with the amount `"12,900"`). The article shows only its loop; the complete program, `DeadLetters.java`, is at the top of the solution, so open that first or write the rest yourself. Then write `ReplayDeadLetters.java`, which reads every record from the dead-letter topic, repairs it (here: remove the thousands separator), and republishes it to the original topic **with the same key**, adding a `replayed-from` header.

Show that the invoicing consumer, resuming in its group, processes the repaired record. Why must the key stay the same, and what could still go wrong with ordering?
