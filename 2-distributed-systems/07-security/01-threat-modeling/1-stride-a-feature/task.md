importance: 5

---

# Threat model an export feature

The jobs service gets a new feature: `POST /exports` starts a background job that writes all of a tenant's finished jobs to a CSV file in object storage, and emails the tenant admin a download link that works for seven days.

1. Draw the data-flow diagram (on paper is fine): actors, processes, stores, flows and trust boundaries.
2. Walk STRIDE over it and write at least eight threats.
3. Rank them and pick the top three. For each, write the response and the test that would prove it works.
