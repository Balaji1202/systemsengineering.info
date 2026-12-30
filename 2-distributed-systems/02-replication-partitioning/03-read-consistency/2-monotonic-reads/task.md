importance: 3

---

# Monotonic reads with two replicas

The profile service grows a second replica. A user who isn't writing anything reloads a page three times; the load balancer sends the reads to replica A, replica B, and replica A.

Describe how the user could see time go backwards. Then design two fixes, one using user pinning and one using LSNs, and say what each costs.
