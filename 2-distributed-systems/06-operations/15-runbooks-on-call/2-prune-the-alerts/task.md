importance: 4

---

# Prune the alerts

The on-call engineer for the orders service was paged 23 times last week. These are the alerts that fired, with how often and what the engineer did:

| Alert | Fired | Action taken |
|---|---|---|
| CPU above 80% on a pod for 2 minutes | 11 | None, it went down by itself |
| Error budget fast burn (14.4x, 1h and 5m) | 1 | Rolled back a deploy |
| A pod restarted | 6 | None |
| Disk 85% full on the Postgres host | 1 | Expanded the volume the next morning |
| Oldest ready job older than 60 s for 5 minutes | 3 | Scaled the workers twice; once it was a deploy, resolved itself |
| Certificate expires in 14 days | 1 | Renewed it the next day |

For each alert: keep it as a page, demote it to a ticket, change it, or delete it. Justify each decision in one line.
