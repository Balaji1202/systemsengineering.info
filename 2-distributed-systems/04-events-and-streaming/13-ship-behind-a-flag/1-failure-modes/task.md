importance: 5

---

# Write the failure-mode table

For the invoicing change in the article (order service with an outbox, a relay, Kafka, an invoicing consumer that stores PDFs and invoice rows), write the failure-mode table with at least eight rows. Columns: what fails, what happens, how it's detected, how it recovers.

Include: the broker down, the relay down, the consumer down, the consumer slow, a poison message, a duplicate delivery, the PDF storage down, and someone turning the flag off with events still in the topic.
