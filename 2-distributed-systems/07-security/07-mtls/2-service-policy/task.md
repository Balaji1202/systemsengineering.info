importance: 3

---

# A caller policy for three services

Three internal services call each other over mTLS: `orders`, `billing` and `notifications`. Billing reads orders and marks them paid; notifications reads orders to send emails; nothing but an admin tool may delete orders; billing and notifications never call each other.

1. Write the policy as a table: caller, target, allowed operations.
2. Where would you enforce it, and what does a denied call return?
3. A team proposes a single client certificate, `CN=internal-services`, shared by all three "to keep things simple". What do you lose?
