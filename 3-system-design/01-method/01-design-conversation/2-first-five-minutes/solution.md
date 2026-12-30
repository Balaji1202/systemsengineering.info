**Clarifying questions**

| Question | Why it matters |
|---|---|
| Which side are we designing: customers, restaurants, couriers, or all three? | Three apps share data but have very different load and latency needs. |
| How many orders per day, and in how many cities? | Sets the scale and whether we partition by city. |
| Do we dispatch couriers ourselves, with live tracking? | Live courier locations are a write-heavy, real-time problem ([Nearby search](info:nearby-search) is a deep dive on it). |
| Who handles payment? | A provider; we must handle ambiguous outcomes ([Payments](info:payments)). |
| How fresh must menus and availability be? | "Sold out" a minute late is annoying; ordering an item that doesn't exist is worse. |
| Is there a peak we must survive (Friday 7 pm, a promotion)? | Peak-to-average ratio drives capacity. |

**Read back**

- **Functional:** browse nearby restaurants and menus; place an order and pay; restaurant accepts or rejects; assign a courier; track the order live; notify the customer at each step.
- **Non-functional:** an order is placed and charged exactly once; order status changes reach the customer within a few seconds; browsing tolerates slightly stale menus; the system survives a 5x dinner peak; courier positions update every few seconds.
- **Out of scope:** reviews, restaurant onboarding, promotions engine, courier payouts. Mention them, so the listener knows you saw them.

**What you've found already:** the two hard parts are the order-and-payment flow (correctness) and courier tracking and dispatch (high write rate, real-time). Say so; it tells the interviewer where you'll go deep.
