importance: 4

---

# A design-review checklist

Pull this part's ideas together into a one-page checklist you could use in any design review, under five headings: failure, load, data, operations, and cost and simplicity. Three to five questions per heading.

Then apply it to this design: "Orders go to a Postgres primary with one asynchronous replica. The order-history page reads from the replica. Order events are cached in Redis, sharded across three nodes with `hash(orderId) % 3`."
