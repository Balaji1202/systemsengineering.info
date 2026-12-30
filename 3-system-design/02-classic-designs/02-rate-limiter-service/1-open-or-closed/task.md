importance: 5

---

# Fail open or fail closed?

Redis, the limiter's central store, becomes unreachable. For each rule, decide whether the gateway should fail open or fail closed, and what local fallback (if any) it should apply:

1. `POST /login`: 5 attempts per account per 15 minutes.
2. `GET /products`: 600 requests per minute per API key, protecting the catalog database.
3. `POST /exports`: 10 large CSV exports per tenant per day; each export costs real compute money.
4. `POST /sms/verify`: 3 SMS codes per phone number per hour; each SMS costs money and abuse is common.
