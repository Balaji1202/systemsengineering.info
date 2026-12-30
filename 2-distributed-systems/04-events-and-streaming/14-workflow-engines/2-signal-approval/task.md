importance: 3

---

# Wait for an approval

Orders over 1,000 euros need a manager's approval before they're charged. The approval arrives as a webhook from an internal tool, possibly days later, possibly twice. If nobody approves within 3 days, the order is cancelled and its stock released.

Describe, in workflow terms, how you'd build this: the workflow steps, how the webhook reaches the right run, what happens when the webhook is delivered twice, and what happens if the worker crashes while waiting. Then compare with doing it without an engine.
