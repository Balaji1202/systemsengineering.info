importance: 4

---

# Now limit LLM spend per tenant

Your API proxies calls to a large language model. You must enforce a budget of 2 million tokens per tenant per day. The trouble: you only know how many tokens a call used **after** it finishes (output length isn't known in advance), and calls take 5 to 60 seconds.

Change the design. How do you charge a request whose cost you don't know yet, and what's the worst-case overshoot?
