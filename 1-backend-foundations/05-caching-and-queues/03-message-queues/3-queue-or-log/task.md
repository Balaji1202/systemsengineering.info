importance: 3

---

# Queue or log?

For each of these, would you use a queue (one consumer per message, deleted when done) or a log (history kept, several independent readers)? Give one sentence of reasoning each.

1. Resizing every uploaded profile photo to three sizes.
2. "Order placed" events that the email service, the analytics pipeline and the fraud checker all need.
3. Sending password-reset emails.
4. Rebuilding a search index from scratch after changing how documents are indexed.
