importance: 3

---

# Narrow the export job

The nightly export job writes CSV files to `order-exports/reports/` in a bucket and reads nothing. Today it runs with the broad `s3:*` on `*` policy from the article. Write the replacement statements, add a guardrail so nothing may ever touch `order-exports/reports/legal-hold/`, and list four requests (with expected decisions) you'd run through the evaluator to prove it.
