importance: 3

---

# Pick an engine

For each workload, would you lean towards a B-tree or an LSM-tree engine? One or two sentences each.

1. An IoT platform ingests 200,000 sensor readings per second and mostly queries the last hour per sensor.
2. An order service: 300 writes and 5,000 reads per second, transactions across orders and payments, strict p99 latency.
3. An audit log that's written constantly, almost never read, and must be kept for seven years.
