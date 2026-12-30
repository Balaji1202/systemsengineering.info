importance: 5

---

# Crash the counter

Complete the program from the article: generate the 20,000 events from [Stream processing](info:stream-processing) (same seed and delays), produce them in arrival order to a new one-partition topic, create the tables, crash the consumer after 7,250 events, restart it, and print the per-minute counts against the truth plus the "counted + late" check.

Then try other crash points, including several crashes in one run. The check must always add up to 20,000, and the counts must not change.
