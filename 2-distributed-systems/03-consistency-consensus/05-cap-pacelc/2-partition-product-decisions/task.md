importance: 3

---

# Consistency or availability?

A food-delivery app runs in two regions. During a network partition between them, should each feature refuse requests in the region cut off from the primary data (C), or keep working and reconcile later (A)? Say what users would see either way.

1. Browsing restaurants and menus.
2. Placing an order and charging the card.
3. Editing your saved delivery addresses.
4. A courier marking an order "delivered".
