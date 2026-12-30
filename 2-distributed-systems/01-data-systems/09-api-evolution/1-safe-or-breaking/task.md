importance: 5

---

# Safe or breaking?

For each change to an order API, say whether it's safe or breaking during a rolling deploy with old mobile clients still in use, and why:

1. Add `"estimatedDelivery": "2027-01-04"` to the order response.
2. Change `"total": 4999` (cents) to `"total": 49.99` (euros).
3. Make the `couponCode` request field required.
4. Add `"RETURNED"` to the possible `status` values.
5. Start rejecting phone numbers without a country code, which used to be accepted.
6. Remove the `GET /orders/{id}/invoice` endpoint, which the web app stopped calling a year ago.
