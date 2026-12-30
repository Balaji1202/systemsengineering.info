1. **Login: fail closed, or a strict local limit.** The limit exists to stop password guessing. Failing open during an outage hands an attacker unlimited guesses at exactly the moment you're distracted. A local fallback of, say, 5 attempts per account per gateway instance is acceptable (with 20 gateways, the worst case is 100 attempts, still far from brute force). Some legitimate users may be blocked for a few minutes; that's the right trade.

2. **Catalog reads: fail open with a local fallback.** This limit protects capacity. Rejecting every catalog request turns a Redis outage into a full outage. Fall back to `600 / N` per instance: inaccurate, but it still caps a runaway client. Alert, because you're running with weaker protection.

3. **Exports: fail closed (or a strict local limit of 1 per tenant per instance).** An export isn't urgent; a delayed export is a minor annoyance, while unlimited exports cost real money and can overload the export workers. Queue the request and tell the user it will run later, rather than a bare error.

4. **SMS verification: fail closed.** SMS pumping fraud (attackers triggering thousands of SMS to premium numbers) is a real and expensive abuse. Each message costs money and can't be undone. Better to show "try again in a few minutes" to a few real users.

The pattern: fail open when the limit protects **capacity** and the downstream can absorb a short burst; fail closed when it protects **money or security** and an overshoot can't be undone. Make this a per-rule setting in the rule store, not a global switch.
