importance: 4

---

# Which reads can use a replica?

An online store sends some reads to asynchronous replicas. For each read, say whether a replica is fine, and if not, what the user would see:

1. The product listing page.
2. The order confirmation page, loaded right after checkout.
3. The "My orders" page, loaded a day after the last order.
4. The stock check that decides whether "Add to cart" is enabled.
5. The admin panel's "revenue today" number.
