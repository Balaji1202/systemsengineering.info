importance: 4

---

# Guard the fix

Write the regression guard for the investigation: a check that calls the handler logic of `OrdersService` (the `joined` method, or `nPlusOne` to see it fail) through a query-counting connection and fails if more than 1 query runs. Reuse the counting proxy from [N+1 queries](info:n-plus-one).

Then answer: why is this guard better than a test that asserts "`GET /orders` responds in under 20 ms"?
