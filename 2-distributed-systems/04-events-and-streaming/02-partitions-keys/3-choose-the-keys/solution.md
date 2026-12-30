1. **Driver id.** A consumer needs a driver's positions in order (the latest must win). There are many drivers, so load spreads well. Skew is unlikely per driver, but a key like "city" would be a disaster: one big city would get its own hot partition.
2. **Ride id.** The steps of one ride must be processed in order (a cancellation after acceptance means something different from one before). Rides are numerous and short-lived, so spread is excellent. Keying by rider or driver would also keep order, but coarser keys are more prone to skew and aren't needed.
3. **Payment id, or the ride id** if consumers must see a ride's payment events in order relative to each other (a refund after its capture). Payment volume is lower; skew only appears if you key by something like merchant or currency.

In all three, include a sequence number or timestamp in the event so a consumer can notice reordering if the partition count ever changes.
