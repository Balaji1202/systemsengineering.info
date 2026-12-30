importance: 4

---

# Publish a new article version

Create the `articles` and `chunks` tables from the article in a database of your own, with version 2 of `returns-window` as the current version.

The help team publishes version 3, which now has two chunks: "You can return most items within 60 days of delivery." and "Final-sale items cannot be returned."

1. Write the SQL the ingestion worker runs so that no search ever sees a mix of version 2 and version 3 chunks.
2. Make it safe if the worker processes an older publish event *after* this one (events can arrive out of order).
3. Write the cleanup that removes superseded chunks.
