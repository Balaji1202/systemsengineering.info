importance: 3

---

# Fan-out in a team chat

A team chat app shows each user an unread count per channel. Most channels have 5 to 50 members; a few company-wide channels have 40,000.

When a message is posted, you could increment an unread counter for every member (fan-out on write), or compute the count when a user opens the app by counting messages newer than their last-read position (fan-out on read).

Estimate the work of each approach for a small channel and for a company-wide channel, and propose a rule.
