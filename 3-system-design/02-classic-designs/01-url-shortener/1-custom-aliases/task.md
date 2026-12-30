importance: 5

---

# Now support custom aliases

The product team wants paying customers to choose their own codes: `sho.rt/spring-sale` instead of `sho.rt/aZ3k9Qp`. Aliases are 3 to 30 characters of letters, digits and hyphens.

Extend the design. Answer:

1. How do generated codes and custom aliases share one namespace without ever colliding?
2. Two customers submit `spring-sale` at the same moment. What happens, step by step?
3. What new abuse does this open, and how do you limit it?
