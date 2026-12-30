importance: 5

---

# Build and break the pipeline

Put the pieces from the article together into one program, `OutboxDemo.java`:

1. Create the four tables and a topic with 3 partitions.
2. Start two relay threads and one consumer thread. Each loops forever; when a `Crash` escapes, it closes its database connection and Kafka client without committing, and starts over with fresh ones.
3. Place 1,000 orders for 50 customers while they run.
4. Inject crashes at the four failpoints with the probabilities from the article.
5. Wait until `processed_events` has 1,000 rows, stop everything, and print the crash counts, the delivered/applied/skipped counts and the three invariants.

Run it a few times. Your crash counts and delivery numbers will differ; the invariants must not.
