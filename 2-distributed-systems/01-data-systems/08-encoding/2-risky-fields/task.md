importance: 5

---

# Find the risky fields

This order comes from a Java service and is read by a TypeScript frontend and a Python analytics job:

```json
{
  "orderId": 1844674407370955161,
  "total": 49.99,
  "currency": "EUR",
  "status": "SHIPPED",
  "placedAt": "30/12/2026 14:05",
  "giftMessage": null,
  "items": [{"sku": "MUG-01", "qty": 2, "unitPrice": 24.995}]
}
```

Find every field whose encoding could cause a bug, say what the bug would be, and propose a better encoding.
