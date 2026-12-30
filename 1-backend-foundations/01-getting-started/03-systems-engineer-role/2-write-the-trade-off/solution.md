One possible answer:

> We'll store sessions in Redis instead of in each server's memory, because with three servers behind a load balancer a user's next request may land on a server that has never seen their session, and in-memory sessions are also lost on every deploy. We give up some speed and simplicity: each request now makes a network call to Redis (well under a millisecond on the same network, but not free), and Redis becomes a dependency whose outage logs everyone out. We'll protect against that by keeping Redis on its own with persistence turned on, and by monitoring it. We'll revisit this if Redis latency shows up in our request traces, or if we move to stateless signed tokens for sessions.

Things a good answer includes:

- **The alternative is named.** Here the real alternatives are in-memory sessions with "sticky" load balancing (each user always goes to the same server) or stateless tokens. Mentioning sticky sessions and why you didn't choose them (uneven load, sessions still lost when a server restarts) makes the decision stronger.
- **The cost is honest.** A new dependency with its own failure mode is the main cost, not the extra network hop.
- **The revisit condition is measurable**, such as latency seen in traces, not "if it becomes a problem".

There's no single right answer. A team could reasonably choose sticky sessions for a small internal tool. What matters is that the reasoning is visible.
