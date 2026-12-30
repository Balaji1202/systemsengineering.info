importance: 5

---

# Someone adds a user_id label

A developer on the checkout team adds a label to an existing metric so they can debug one customer's slow requests:

```text
checkout_request_seconds_bucket{route, code, instance, le, user_id}
```

The service has 12 routes, 4 status codes seen in practice, 30 instances and 14 histogram buckets. 2 million distinct users check out per day.

1. How many series did this metric have before, and how many can it reach in a day after the change?
2. What happens to the metrics platform if nothing stops it?
3. Design the protection, and say what the developer should have done instead.
