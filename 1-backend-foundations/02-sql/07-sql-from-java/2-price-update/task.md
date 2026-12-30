importance: 4

---

# Apply a price list

Purchasing sends a list of new prices as `(sku, price)` pairs. Write a method that applies the whole list with **one batch** of `UPDATE` statements, in one transaction. If any SKU in the list doesn't exist, apply nothing and return the unknown SKUs; otherwise commit and return an empty list.

Test it with a list containing `LIG-001` at 69.00, `TEX-009` at 15.00 (which doesn't exist), and `DEC-001` at 19.50. Then again without `TEX-009`.
