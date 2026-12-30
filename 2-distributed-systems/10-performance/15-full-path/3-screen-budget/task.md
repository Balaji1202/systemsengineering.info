importance: 3

---

# Find the slice that breaks the budget

The order-list screen has the budget from the article (300 ms at the p75 on mobile). Real-user monitoring shows a p75 of 750 ms. You also know, at the p75:

- `Server-Timing` total: 70 ms (database 45 ms, of which 30 ms is 12 queries),
- the response is 380 KB uncompressed, sent without compression,
- the page makes the request only after a 120 ms JavaScript bundle has run,
- parse and render take 150 ms.

Which slices are over budget, and what would you change first?
