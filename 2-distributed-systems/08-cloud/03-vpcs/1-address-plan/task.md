importance: 5

---

# An address plan for three environments

Extend `Cidr.java` to plan the networks for dev, staging and prod:

- each environment gets its own `/16` from `10.20.0.0/14`;
- each `/16` has public, app and data subnets in **three** zones (nine subnets);
- every subnet must have room for at least 2,000 usable addresses on AWS.

Print the plan, and check in code that no two subnets anywhere overlap.
