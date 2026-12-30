# The systems engineer's role

A customer clicks "Pay" twice. The payment provider takes nine seconds to answer. The database is up, but the cache in front of it isn't. Each of these needs a decision made in advance: what should happen when something is slow, repeated, or broken?

Systems engineering is the habit of making those decisions everywhere behind the API, where failures are less visible and more expensive. This article describes what experienced systems engineers actually do, and the principles that the rest of the tutorial turns into techniques. There's no code yet; the next chapter starts with [SQL](info:select-basics).

## Knowing tools isn't the job

It's tempting to think a senior engineer is someone who knows every database, queue, and cloud service. Tools matter, but they change every few years, and anyone can read a manual. What experienced engineers have is a way of thinking that carries over from one tool to the next. It comes down to three skills.

## Predict failure

Before a design ships, a good engineer can say how it will break: under load, when a dependency dies, when two things happen at once, and when a human makes a mistake at 3 a.m.

Take a checkout endpoint that does three things in order:

1. Insert the order into the database.
2. Call the payment provider to charge the card.
3. Mark the order as paid.

On a demo, it works every time. Now ask how it fails:

- **The payment call is slow.** It takes 20 seconds instead of 200 milliseconds. Every request waiting on it holds a thread and a database connection. Soon there are none left, and requests that have nothing to do with payments start failing too.
- **The payment succeeds, but the response is lost.** The card was charged, but the network dropped the reply, so your code sees a timeout. Did it work? You can't tell. If you retry, you may charge twice. If you don't, you may ship nothing to a customer who paid.
- **The server crashes between steps 2 and 3.** The customer was charged, and the order stays "pending" forever.
- **The user clicks twice.** The button was disabled, but the request was retried by a proxy, or the user refreshed the page. Two orders, two charges.

None of these show up in a test that calls the endpoint once on a laptop. All of them happen in production, given enough traffic. Each has a standard answer that you'll learn: timeouts and [reliability patterns](info:reliability-patterns), idempotency keys, [transactions](info:sql-from-java) and the [outbox](info:outbox) pattern, and [delivery semantics](info:delivery-semantics) for messages.

The habit to build: for every arrow in a diagram, ask what happens if that call is slow, fails, or happens twice. For every piece of state, ask what happens if two requests change it at the same time.

## Decide with trade-offs

Every design choice gives something up. A cache makes reads fast and gives up freshness. A replica adds read capacity and gives up the guarantee that you read your own latest write. A queue smooths out traffic spikes and gives up the immediate answer. There's rarely a choice that's better in every way, and the answer to most design questions starts with "it depends on…".

The skill is to say exactly what it depends on, and to write it down. A useful shape for a decision:

> We'll cache product pages in Redis for 60 seconds, instead of reading PostgreSQL on every request, because product pages are 90% of our reads and the database is near its limit. We give up freshness: a price change can take up to a minute to appear. We'll revisit this if price changes need to be visible immediately, for example during a flash sale.

It names the choice, the alternative, the reason, the cost, and what would change the decision. Written down, it lets your team argue with the reasoning instead of with you, and it lets someone a year later understand why the system looks the way it does. In [Maintainability and ADRs](info:maintainability-adr) you'll write these as architecture decision records.

## Make others better

A design that only its author understands is a liability. When that person is on vacation and the system breaks, nobody can fix it. Good systems engineers simplify: fewer moving parts, clear ownership, runbooks that someone else can follow, and dashboards that show what's wrong without needing the author to interpret them.

This is why so much of the tutorial is about operations: [observability](info:observability-red), [runbooks and on-call](info:runbooks-on-call), and [incident case studies](info:incident-case-studies). A system is only as good as the team's ability to run it.

## Principles that guide the rest of the tutorial

Here are ten principles that experienced engineers tend to agree on. Each will come back as a concrete technique:

1. **Measure before you optimize.** Guesses about where time goes are usually wrong. Profile, then fix the biggest cost ([Latency, throughput and queueing](info:latency-throughput-queueing)).
2. **Assume every network call can fail, repeat, or be slow.** Networks lose and duplicate messages, and you can't tell a slow server from a dead one ([Unreliable networks](info:unreliable-networks)).
3. **Make operations idempotent so retries are safe.** If doing something twice has the same effect as doing it once, you can retry freely ([Reliability patterns](info:reliability-patterns)).
4. **Keep state in as few places as possible, and know who owns each piece.** Every copy of data, whether a cache, a replica, or a search index, is a copy that can be wrong ([Caching patterns](info:caching-patterns), [Replication](info:replication)).
5. **Prefer boring technology.** A well-understood tool with known failure modes beats a new one with unknown ones. Spend novelty only where it gives a real advantage. PostgreSQL and Redis appear throughout this tutorial for that reason.
6. **Design the failure path first.** The happy path is easy. What does the system do when Redis is down ([When Redis goes down](info:redis-outage))?
7. **If you can't observe it, you can't operate it.** Logs, metrics, and traces aren't extras: they're how you find out what's wrong ([Observability with RED metrics](info:observability-red)).
8. **Small, reversible changes beat big, clever ones.** Deploy in small steps, behind flags, with a way back ([Deployment strategies](info:deployment-strategies), [Ship behind a flag](info:ship-behind-a-flag)).
9. **Write decisions down.** Reasoning that lives only in someone's head leaves with them ([Maintainability and ADRs](info:maintainability-adr)).
10. **Teach what you learn.** Explaining something is the best test of whether you understand it.

A short way to remember the difference between writing code and engineering a system: code makes something work; engineering makes it keep working under conditions nobody tested, and lets you explain why.

## The same skills for AI systems

AI features don't change any of this; they add a dependency with unusual properties. A model call is a slow network call (seconds, not milliseconds), it costs money per request, it can fail or be rate-limited, and its output isn't the same twice. An agent that calls tools is a program that makes decisions you didn't write, and some of those decisions have real effects, like a refund.

So the questions are the familiar ones. What happens if the model call times out halfway through a multi-step task? What if a tool call is retried and the refund is issued twice? Where is the conversation state stored, and what happens when the server restarts? How do you see why a request took 12 seconds? [aiengineering.info](https://balaji1202.github.io/aiengineering.info/) teaches the model side of those answers. This tutorial teaches the systems side, and Part 3 combines them in designs such as an [AI assistant platform](info:ai-assistant-platform) and an [LLM gateway](info:llm-gateway).

## Summary

- The job isn't knowing every tool; it's three skills that outlast tools: predicting failure, deciding with trade-offs, and making the team better.
- For every call, ask what happens if it's slow, fails, or happens twice. For every piece of state, ask what happens under concurrent changes.
- State decisions as a choice, an alternative, a reason, a cost, and what would change your mind, and write them down.
- Simple, observable, well-documented systems are better than clever ones only their author can run.
- AI systems need the same skills: a model call is a slow, costly, unpredictable dependency, and an agent is code that takes actions you must make safe.
