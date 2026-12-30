importance: 4

---

# What does it survive?

A checkout service runs as three identical instances behind a load balancer, in one availability zone. They share one Postgres primary with one asynchronous replica, and a Redis cache. Deploys go to all three instances at once.

For each fault, say whether the service survives it, whether the fault is hardware, software, or human, and whether adding more of the same redundancy would help:

1. One app server's disk dies.
2. A release has a null-pointer bug on orders with an empty coupon code.
3. The availability zone loses power.
4. An engineer runs `DELETE FROM orders` without a `WHERE` on the primary.
5. Redis is restarted and comes back empty.
