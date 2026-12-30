importance: 4

---

# Rename a field safely

`order.placed` has a field `customer_id`. The business now calls them buyers, and the team wants `buyer_id`. Two consumers read the topic: invoicing and analytics. The topic has 30 days of retention, and analytics sometimes replays it from the beginning.

Write the expand-and-contract plan: the steps, what each service runs at each step, and when the old field can stop being written.
