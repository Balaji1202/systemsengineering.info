importance: 4

---

# Defend the design

A reviewer reads your design for asynchronous invoicing and asks these questions. Answer each in two or three sentences, linking to what you'd measure or show.

1. Why not publish to Kafka right after the database commit? It's simpler than an outbox.
2. Your consumer commits offsets after processing. So you'll get duplicates. Why is that acceptable?
3. What key do you use, and what ordering does the invoicing consumer need?
4. Ten consumers will make this faster, right?
5. How would you know if 1 percent of orders silently never got an invoice?
6. You said the idempotent producer prevents duplicates. Why do you still deduplicate in the consumer?
7. What does the customer see if invoicing is ten minutes behind?
