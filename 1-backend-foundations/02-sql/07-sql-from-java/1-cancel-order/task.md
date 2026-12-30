importance: 5

---

# Cancel an order

Write `cancelOrder(Connection conn, long orderId)` in plain JDBC. In one transaction it should:

1. Set the order's status to `cancelled`, but only if it's currently `pending` or `paid`. Shipped orders can't be cancelled.
2. Mark the order's `captured` payments as `refunded`.

If the order can't be cancelled, nothing may change and the method throws. Test it on a freshly loaded database with order 2 (paid) and order 1 (shipped), and print what happened.
