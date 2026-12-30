# The design conversation

Someone proposes how to build a feature. Others ask "what happens when the payment provider is down?" or "what happens with 10 million rows?", and a good proposer answers from first principles instead of from memory. That conversation, held at the scale of a whole product, is **system design**: clients, services, databases, queues and the failures between them.

It happens in two places. At work, it's the design review before a team builds something big. In hiring, it's the system design interview: 45 minutes, a vague prompt like "design a chat app", and a whiteboard. The skills are the same, and this part of the tutorial practices both.

Below: what a good design discussion shows, and a framework that keeps you on track. The rest of the part applies it: [Estimation](info:estimation) and [Design documents](info:design-docs) finish the method, then twelve classic designs, starting with [a URL shortener](info:url-shortener), each end with a version you could present in 45 minutes.

## What a good design discussion shows

Nobody is checking whether you memorized how a famous product works. A reviewer, or an interviewer, is looking for these things:

1. **Clarifying before building.** You turn a vague prompt into requirements and numbers.
2. **Structure.** A clear order the listener can follow and interrupt.
3. **Numbers that decide things.** Estimates change the design; they aren't decoration.
4. **Explicit trade-offs.** Every choice has a cost, and you name it.
5. **Depth where it matters.** You can go several levels down on the one or two hard parts.
6. **Failure thinking.** You ask what breaks, and design for it.
7. **Operations.** How the system is deployed, observed, secured and changed.
8. **Honesty.** You say what you don't know and how you'd find out.

None of these is about drawing more boxes. A design with five boxes and a crisp answer to "what happens when this one fails?" beats a design with twenty boxes and no answer.

## The framework

Here is an order that works for almost any prompt, with times for a 45-minute discussion:

![The design conversation, minute by minute](design-conversation-timeline.svg)

**1. Requirements (about 5 minutes).** Split them in two:

- **Functional:** what the system does. "Shorten a URL. Redirect. Count clicks."
- **Non-functional:** how well it must do it. Latency, availability, consistency, durability, scale, security, cost.

Ask who the users are and what's out of scope. Write the answers down where everyone can see them.

**2. Numbers (about 3 minutes).** Requests per second (average and peak), the read-to-write ratio, storage growth, bandwidth, cache size. Round aggressively. [Estimation](info:estimation) shows how, and what each number tells you.

**3. API and data model (about 5 minutes).** The two or three core operations with their requests and responses. The entities, and the **access patterns** they imply: "look up one link by code" and "list a user's links, newest first" lead to different keys and indexes.

**4. Architecture (about 7 minutes).** A box-and-arrow diagram that meets the numbers: clients, edge, services, stores, queues. Then trace one read and one write through it, out loud. Tracing catches missing boxes faster than staring at them.

**5. Deep dives (about 15 minutes).** The hard parts. Usually the numbers point at them: the bottleneck, a hot key, the fan-out, ordering, ID generation, an operation that must happen exactly once. This is the biggest block on purpose: it's where depth shows.

**6. Failures and trade-offs (about 7 minutes).** For each component: what happens when it's down, slow, or duplicates a message? What did you give up, and what alternative did you reject and why?

**7. Operations and evolution (about 3 minutes).** Metrics and alerts, rollout and rollback, capacity, cost, security, and the first change you expect to make.

```smart header="Scale the times, keep the order"
In a 30-minute slot, shrink everything except the deep dives. In a two-hour design review at work, the order holds, but numbers and failures get much more time, and you'll bring measurements instead of estimates.
```

### Say the plan out loud

Start by saying the framework in one sentence:

> "I'll clarify requirements, estimate the load, sketch the API and data model, draw the architecture, then go deep on the hardest parts and the failure modes."

It gives the listener a map, so they can say "skip the API, I care about the storage", and it buys you a few seconds to think. Then check in at each step: "That's the architecture. The numbers suggest the hard part is the write fan-out. Shall I go there?"

## The first five minutes, worked through

Suppose the prompt is: **"Design a system that sells concert tickets."**

A weak start draws a load balancer. A strong start asks questions, each because the answer would change the design:

| Question | Why it matters |
|---|---|
| Assigned seats, or general admission? | Assigned seats mean each seat can be sold once: a contention problem. |
| How big is the biggest on-sale? | 50,000 seats and 2 million fans at 10:00 sharp is a thundering herd, not a steady load. |
| How long may a seat be held during checkout? | Holds need expiry, so abandoned carts release seats. |
| Who takes the payment? | A provider; we must handle its timeouts without double-charging ([Payments](info:payments)). |
| Is fairness a requirement? | A virtual waiting room changes the front of the architecture. |

Then say the requirements back, short:

- **Functional:** browse events, hold seats for 10 minutes, pay, get a ticket.
- **Non-functional:** a seat is never sold twice (correctness over availability, for this one operation), the site survives a 100x spike at on-sale time, browsing may be slightly stale.
- **Out of scope:** resale, recommendations.

Notice what happened: the conversation already found the two hard parts (seat contention and the spike), and you haven't drawn anything. The numbers come next, and they'll tell you how hard each part is.

```warn header="Don't design the famous product"
"Design Twitter" doesn't mean "recite Twitter's architecture". You'll get the requirements wrong (theirs aren't yours), and you'll present choices you can't defend. Design for the requirements you just agreed on, and use what you know about real systems only to check your reasoning.
```

## Going deep, and steering

In the deep dives, pick the parts that are hard **for these requirements**. A URL shortener's hard part is code generation and caching; a payment system's is ambiguity after a timeout; a chat system's is ordering and reconnects. Each design in this part ends with a section called "In the interview" that names the three deep dives most likely to come up.

When you go deep, go several levels down:

- **Level 1:** "We'll cache hot links."
- **Level 2:** "In Redis, with a TTL, filled on a miss."
- **Level 3:** "When a viral link's entry expires, thousands of requests miss at once and hit the database. Coalesce concurrent misses for the same key, or refresh hot entries before they expire."

Level 3 is where you show you've run systems, not just read about them. Everything in Parts 1 and 2 of this tutorial is level-3 material: [caching patterns](info:caching-patterns), [replication lag](info:read-consistency), [the outbox](info:outbox), [fencing tokens](info:process-pauses-fencing).

**When you don't know**, say so, and say how you'd find out: "I don't know how many connections one gateway holds on this stack. I'd measure it with a load test before sizing the fleet; for now I'll assume 50,000." That's a strong answer. Guessing confidently is a weak one.

## Start from the client

A design that starts at the database often misses what the user actually waits for. Start from the client and follow one request all the way through:

- **Perceived latency.** What does the user wait for on each screen? That decides the API shape, pagination, and what to cache.
- **Real-time clients.** A client that holds a connection will drop it and reconnect. Design both ends of the protocol, not just the server.
- **Waterfalls.** Three sequential calls are slower than one, whether a client calls services or services call each other.
- **Contracts.** Error shapes, idempotency, and versioning matter most to the caller. Design them from the caller's side.

## Summary

- A design discussion shows clarifying questions, structure, numbers that decide things, named trade-offs, depth, failure thinking, operations and honesty.
- Follow one order: requirements, numbers, API and data model, architecture, deep dives, failures and trade-offs, operations.
- In 45 minutes, spend about a third on deep dives. Say the plan out loud and check in at each step.
- Every clarifying question should be one whose answer changes the design.
- Go three levels deep on the hard parts, and when you don't know, say how you'd find out.
