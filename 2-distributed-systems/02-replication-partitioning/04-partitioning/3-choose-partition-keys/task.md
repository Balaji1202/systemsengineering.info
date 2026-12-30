importance: 4

---

# Choose partition keys

A team chat product stores `messages` (billions of rows), `channels`, and `workspaces` (one per customer company). The busiest queries are:

- load the latest 50 messages of a channel;
- search a workspace's messages by keyword;
- an admin export of all messages in a workspace for a date range.

Choose a partition key for `messages`, and name the most important query it makes slower.
