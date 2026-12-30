importance: 4

---

# Pick the settings

A product team gives you two requirements for search over the `items` table from this article:

1. The unfiltered search must find at least 99% of the true 10 nearest neighbors, with p95 latency under 5 ms.
2. Search inside one tenant must return 10 results with at least 90% recall. There are 20 tenants of similar size, and the tenant is always in the `WHERE` clause.

Using the measurements in the article, choose an index type and settings for each, and say how you would keep checking that the requirements still hold.
