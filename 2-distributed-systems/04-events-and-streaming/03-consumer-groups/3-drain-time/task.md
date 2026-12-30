importance: 3

---

# How long until it drains?

A topic has 4 partitions. Events arrive at 800 per second, spread evenly by key. Each consumer handles 250 per second. After an outage, the group has a backlog of 60,000 events, evenly spread.

1. With 4 consumers, how long until the backlog is gone?
2. With 2 consumers?
3. With 6 consumers?
4. One partition's backlog is 30,000 and the other three share the remaining 30,000 evenly. With 4 consumers, how long until all lag is gone?
