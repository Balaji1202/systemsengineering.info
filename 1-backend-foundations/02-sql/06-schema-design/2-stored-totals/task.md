importance: 3

---

# Stored totals drift

Try denormalization and see how it fails:

1. Add a nullable `total numeric(10,2)` column to `orders`.
2. Fill it with each order's items total, using one `UPDATE`.
3. Change the quantity of one item, as a bug elsewhere in the code might, without touching `orders.total`.
4. Write a query that finds every order whose stored total no longer matches its items.

Run `shop.sql` afterwards to restore the original schema.
