importance: 4

---

# The price of a threshold

A support assistant answers 1,000,000 questions a month. A model call costs $0.01. Your exact cache already catches 30% of requests. From labeled pairs of your own traffic, you estimate for the remaining 70%:

| Threshold | Extra requests served by the semantic cache | Of those, wrong answers |
|---|---|---|
| 0.75 | 25% | 4% |
| 0.85 | 10% | 0.2% |

A wrong answer costs, on average, one support ticket handled by a person at $5. Each semantic lookup costs an embedding call at $0.0001.

Which threshold, if any, should you use? Show the arithmetic.
