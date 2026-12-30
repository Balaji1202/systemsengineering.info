importance: 5

---

# Save, then publish

This handler places an order:

```java
void placeOrder(Order order) throws SQLException {
    orders.insert(order);                                   // commits to PostgreSQL
    redis.xadd("orders", StreamEntryID.NEW_ENTRY,
               Map.of("orderId", order.id()));              // the email worker listens here
}
```

1. Describe two different failures that leave the database and the stream disagreeing.
2. A teammate suggests swapping the two lines. Is that better?
3. What would you do instead?
