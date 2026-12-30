importance: 4

---

# Sort the settings

The orders service needs the settings below. For each, decide: ConfigMap or Secret; environment variable or mounted file; and whether it should have a default. Explain the less obvious choices.

1. `DB_HOST`, the database host name
2. `DB_PASSWORD`, rotated every 30 days
3. `LOG_LEVEL`
4. `PAYMENTS_API_KEY`, for a third-party payment provider
5. `TLS_CERT` and `TLS_KEY`, renewed every 60 days
6. `MAX_PAGE_SIZE`, default 100
7. `FEATURE_ORDER_NOTES`, a feature switch
