importance: 5

---

# Write a runbook

The orders API has a page alert: "OrdersErrorBudgetFastBurn: the 5xx burn rate is above 14.4 over both 1 hour and 5 minutes" (from [SLOs](info:slos)). The API runs as the `orders` Deployment in the `orders` namespace, behind a Service, and uses Postgres. Deploys happen several times a day, and new features ship behind flags.

Write the runbook for this alert, using the structure from the article.
