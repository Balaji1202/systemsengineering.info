**Make edits and deletes messages in the log.** Instead of updating the original row in place and hoping every device notices, append an event to the conversation's log with its own `seq`:

```json
{"type": "edit",   "seq": 1901, "target_seq": 1842, "body": "On my way, 10 minutes"}
{"type": "delete", "seq": 1902, "target_seq": 1855}
```

Devices already sync "everything after my last `seq`", so a device that was offline for a week receives the edit and the delete in order, like any other message, and applies them to its local copy. Nothing new is needed in the sync protocol. It's an event log for one conversation (to go further: [CQRS and event sourcing](info:cqrs-event-sourcing)).

**The server also updates the stored message** (the edited body, or a tombstone for a deleted one), so history fetched by `GET /messages?before=...` shows the current version. The log entries say what happened; the message row says what's true now.

**Rules to enforce on the server:**

- Only the sender may edit, and only within 15 minutes of the original's `created_at` (by the database clock, not the client's).
- An edit to a deleted message is rejected.
- A delete removes the content from the server's copy (that's the user's expectation and often a legal one) and from search indexes; the tombstone keeps the `seq` so the numbering has no confusing holes.

**Ordering edge case:** a device might receive the edit before the original (if it fetched a page from the middle of history). Clients should keep pending edits keyed by `target_seq` and apply them when the original arrives, or simply fetch the original by `seq`.
