importance: 5

---

# Whose tail matters most?

A product page calls three services in parallel and waits for all of them:

- **catalog**: one call, p99 120 ms,
- **pricing**: one call per product in a 10-product carousel (10 parallel calls), p99 80 ms,
- **reviews**: one call, p99 300 ms.

1. For each service, what's the chance that a page view hits at least one of its p99 calls?
2. Which service's tail would you work on first, and why?
