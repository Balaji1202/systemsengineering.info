# Maintainability and decision records

Most codebases have both kinds of corner: code nobody dares to touch, and modules with clear rules that make changes boring. Most of the cost of software isn't writing it. It's **running and changing it for years**, usually by people who didn't write it.

DDIA names three qualities that decide that cost:

- **Operability**: easy for the team to keep running.
- **Simplicity**: easy for a new engineer to understand.
- **Evolvability**: easy to change when requirements shift.

This article covers what each one looks like in a design review, and one cheap habit that helps all three: writing down decisions.

## Operability

An operable system is one where the people on call can see what's happening and act safely. When you review a design, look for:

- **Observability:** metrics, logs, and traces for every component ([the RED method](info:observability-red)).
- **Standard procedures:** runbooks for the failures you already know about ([runbooks and on-call](info:runbooks-on-call)).
- **Safe change:** automated deploys, quick rollback, feature flags.
- **Predictable behavior:** documented limits and timeouts, no surprising defaults.
- **Few knobs:** every setting is a decision someone has to understand at 3 a.m.

## Simplicity

Some complexity comes from the problem: payments really do have refunds, partial captures, and currencies. That's **essential complexity**. The rest comes from how the system was built: a queue nobody needs, an abstraction that leaks, three ways to do the same thing. That's **accidental complexity**, and it can be removed.

A rough test: if a new engineer can't draw the system on a whiteboard in ten minutes, it's too complicated, or it's undocumented. Usually both.

## Evolvability

Requirements change, so systems must too. Evolvability comes from simplicity (you can change what you understand), from good tests, and from data formats and APIs that can change without breaking old readers. [Encoding](info:encoding) and [evolving APIs](info:api-evolution) are about exactly that.

## Architecture decision records

Every system is a pile of decisions: why this database, why a queue here, why no cache there. Six months later nobody remembers why. Then one of two things happens: people are afraid to change a decision, or they repeat a debate that was settled long ago.

An **architecture decision record** (ADR) fixes this. It's a one-page note recording one decision: its context, the options, and the consequences. Here's a template:

```text
# ADR-007: Serve the activity feed from Postgres, not Redis

Status: Accepted (2026-03-12)

## Context
The problem, the constraints, and the numbers.

## Decision
What we'll do, in one or two sentences.

## Alternatives considered
Each real option, and why it was or wasn't chosen.

## Consequences
What gets easier, what gets harder, what we now have to watch.
When we should revisit this decision.
```

Rules that make ADRs useful:

- **One decision per record.** Small is findable.
- **Write down the numbers** you used. "Read latency is about 0.1 ms either way" beats "Postgres is fast enough".
- **Record the rejected alternatives and why.** That's what stops the same debate from restarting.
- **Say when to revisit.** "If feed reads exceed 20,000 per second, reconsider." Every decision is right only under some conditions.
- **Don't rewrite history.** When a decision changes, write a new ADR that supersedes the old one, and mark the old one `Superseded by ADR-012`.
- Keep them in the repository, next to the code: `docs/adr/0007-feed-in-postgres.md`.

```smart header="ADRs and design docs"
An ADR records one decision after it's made. A design doc proposes a whole change before it's built, and usually produces several ADRs. [Design docs](info:design-docs) covers the bigger format; you wrote one in [the capstone RFC](info:capstone-rfc).
```

## A worked example, with measurements

A product shows each user their last 20 activities, newest first. At peak that's about 2,000 reads per second and 200 writes per second, with a target of p99 under 20 ms. The team is split: "Postgres will be too slow, we need Redis."

Instead of arguing, measure. The test: 5 million events (545 MB with indexes) in a Postgres table with an index on `(user_id, created_at)`, and the same events for 200 users copied into Redis sorted sets, scored by timestamp. Then fetch the last 20 events for each of the 200 users, ten times each, after a warm-up. On a laptop, with both servers in local Docker containers, a typical run:

```
Postgres (index)       p50 0.10 ms   p99 0.26 ms
Redis sorted set       p50 0.08 ms   p99 0.21 ms
```

Both are about a hundred times under the target. The difference between them is a few hundredths of a millisecond, less than one network hop adds. **For this workload, the measured advantage of Redis is negligible.** (You'll write this benchmark yourself in the first task.)

Now count what Redis would cost that a benchmark doesn't show: a second system to run, monitor, secure, and upgrade; a second copy of the data to keep consistent with the first (the dual-write problem from [caching patterns](info:caching-patterns)); a warm-up after every restart; one more thing that can fail ([a Redis outage](info:redis-outage)). Those costs are permanent. The benefit, today, is close to zero.

One more measurement is worth taking: the **cold** case. The first queries after a database restart read from disk instead of memory, and can be orders of magnitude slower. That doesn't argue for a second datastore, but it does belong in the capacity plan for restarts and failovers.

So the ADR reads:

```text
# ADR-007: Serve the activity feed from Postgres, not Redis

Status: Accepted (2026-03-12)

## Context
Users see their last 20 activities. Peak load: about 2,000 reads/s and 200 writes/s.
Target: p99 < 20 ms for the read. Measured on 5M events: Postgres p99 0.26 ms,
Redis sorted sets p99 0.21 ms.

## Decision
Read the feed from the existing events table, using the index on (user_id, created_at).

## Alternatives considered
Redis sorted sets per user: slightly faster (0.05 ms at p99), but a second system to run
and a second copy of the data to keep in sync and warm. Rejected: the benefit is too small.

## Consequences
One less moving part; the read path is a single indexed query.
Revisit if feed reads pass 20,000/s, if Postgres CPU stays above 60% at peak,
or if the feed must merge data from several tables.
```

## What goes wrong in real systems

- **Undocumented decisions.** Nobody knows why the queue exists, so nobody dares to remove it.
- **Revisit conditions nobody checks.** "Revisit at 10× load" helps only if someone looks. Put the condition on a dashboard or an alert.
- **Decisions by fashion:** "everyone uses Kafka", with no numbers.
- **Complexity creep:** each new component is cheap to add and expensive to remove.

## Summary

- Maintainability is operability, simplicity, and evolvability: the cost of running and changing the system for years.
- Remove accidental complexity; essential complexity is the problem itself.
- Record each important decision in an ADR: context with numbers, decision, rejected alternatives, consequences, and when to revisit.
- Measure before adding a component. In the feed example, Postgres and Redis were both about a hundred times under the target, so the second datastore wasn't worth its permanent costs.
