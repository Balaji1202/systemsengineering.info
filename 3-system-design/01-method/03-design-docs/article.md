# Design documents and reviews

A good code review points at a real problem, says why it matters, and suggests a way out; a bad one argues about naming and misses the bug. Designs get reviewed too, before any code exists, and the same craft applies.

You wrote your first design document in [the capstone RFC](info:capstone-rfc), and you met the one-decision format in [Maintainability and decision records](info:maintainability-adr). This article goes further: what a design doc for a bigger change needs, how to review someone else's, how to receive a review of yours, and how the outcome gets recorded.

## A design doc for a bigger change

The capstone template (goals, non-goals, API, data model, architecture, failure modes, capacity, alternatives, rollout) still holds. For a change that crosses teams or touches production data, add a few things:

1. **The decision and the ask, at the top.** Two or three sentences: what you propose, and what you need from readers ("approve by Friday", "the payments team to confirm the webhook contract"). Busy reviewers read the top and decide whether to read the rest.
2. **Motivation with evidence.** Not "the feed is slow" but "feed p99 is 1.8 s at peak; 60% of it is the fan-in query" with a link to the dashboard.
3. **Background.** What exists today and why it's not enough, for a reader who is smart but new to this corner of the system.
4. **Numbers.** Load, storage, latency budgets and cost, computed the way [Estimation](info:estimation) shows.
5. **Security and privacy.** What data is involved, who may access it, what an attacker would try ([Threat modeling](info:threat-modeling)).
6. **Rollout, migration and rollback.** How you get from today's system to the new one without downtime, and how you go back if it fails.
7. **Observability and success metrics.** The dashboards and alerts you'll add, and the numbers that say "it worked".
8. **Open questions.** What you don't know yet. Listing them invites help instead of surprise.

A long document isn't a better one. Aim for something a reviewer can read carefully in 20 minutes, with details in appendices.

```smart header="Alternatives are the most-read section"
Experienced reviewers often jump straight to "alternatives considered". It shows whether you understood the problem space. Always include "do nothing" and at least one serious alternative, each with the honest reason you didn't choose it. If a reviewer proposes something you already rejected, the document saves the conversation.
```

## Reviewing a design

Start with a checklist, so you don't forget the dull but important parts. Then add judgment.

| Area | Questions |
|---|---|
| Requirements | Are they stated, testable and agreed? What's explicitly not covered? |
| Numbers | Are there estimates? Are they plausible, and used? Where is the first bottleneck, and how much headroom is there? |
| Data | Do access patterns drive the schema? What's the source of truth? Is there one writer per piece of data? What happens to old data? |
| Consistency | What does each operation guarantee? Where's the idempotency key, the transaction boundary, the lease? |
| Failure | What happens when each component is down, slow, or delivers a message twice? Are timeouts and retries specified and bounded? |
| Security | Authentication, authorization on every object, secrets, injection, tenant isolation, audit. |
| Operations | Deployment, rollback, migrations, capacity, cost, alerts, runbooks, on-call burden. |
| Evolution | How will the API and schema change? What's the first change you expect? |
| Simplicity | Does every component earn its place? Would something simpler meet the requirements? |
| Evidence | Which claims are measured and which assumed? Is there a prototype or load test for the risky part? |

Most real problems hide in the **failure** and **data** rows. A design that says "the service publishes an event after saving the order" has a dual-write bug in one sentence ([The outbox pattern](info:outbox)); a design that says "we retry on timeout" may charge a customer twice.

## Giving critique

Here's an excerpt from a design doc for an order-notification feature:

> When an order ships, the order service updates the order row and then calls the notification service over HTTP, which sends an email and an SMS. If the call fails, the order service retries up to 5 times. Notifications are sent within one second. We expect 50 shipments per second.

And three ways to comment on it.

**Vague:**

> I'm worried about reliability here.

The author can't act on it. Worried about what, exactly?

**Specific, but without severity:**

> What if the order service crashes after updating the row but before calling the notification service?

Better: it names a scenario. But is it blocking? The author can't tell.

**Specific, with severity, consequence and a way out:**

> **Blocking.** If the order service crashes between the row update and the HTTP call, the order is shipped and the customer is never notified, and nothing retries it. Conversely, if the call times out after the email was sent, the retry sends a second email. Could you write the notification request to an outbox table in the same transaction as the order update, and give each notification an idempotency key (order id + event type) that the notification service deduplicates on? See [the outbox pattern](info:outbox) and [Reliability patterns](info:reliability-patterns).

That's the shape to aim for. Habits that make critique useful:

- **Name the scenario and its consequence.** "If X happens, then Y" is actionable.
- **Label severity.** *Blocking*: correctness, security, data loss. *Important*: operational risk, cost. *Suggestion*: an alternative or style. Authors then know what must change before approval.
- **Ask when you're unsure.** "Is the SMS provider's send idempotent? If not, what's the duplicate rate on retry?" is a question, not an accusation.
- **Offer an alternative**, or at least the trade-off you'd want discussed.
- **Say what's good.** "The capacity section is excellent" tells the author what to keep.
- **Prioritize.** Five important comments beat fifty nitpicks. If you have many small ones, group them in one comment.
- **Critique the design, not the person.** "This design loses notifications" rather than "you forgot".

## Receiving critique

Being reviewed is a skill too.

- **Collect before you answer.** Read all the comments first; many resolve each other.
- **Ask for the failure scenario** behind a vague concern: "Which failure are you thinking of?" turns worry into something you can fix or rule out.
- **Separate yourself from the design.** A hole found now is a gift: it's the cheapest moment it will ever be fixed.
- **Disagree with evidence.** A measurement or a small prototype settles what an argument can't. "I load tested the single-primary option at 3x peak; here are the numbers" ends a debate.
- **Close the loop.** Reply to each comment with what changed, or why not, and resolve it.

## The review meeting

Many teams review big designs in a meeting. A format that works:

1. The doc goes out **two days ahead**, and reviewers comment in it.
2. The meeting starts with a **10-minute summary**, not a reading of the document.
3. Discussion goes **section by section**, starting with blocking comments.
4. A facilitator (not the author) keeps time and parks tangents.
5. **Decisions are written down** during the meeting, with owners for open items and a date to follow up.

The author's job in the meeting is to collect, not to win every point.

## Recording the outcome

After the review, the design doc describes what you *intended*. The decisions that came out of the review are worth recording separately, as **ADRs**: one short record per significant decision, with the context, the options, the choice and its consequences ([Maintainability and decision records](info:maintainability-adr) has the template). A year later, when someone asks "why does the notification service have an outbox?", the ADR answers in a minute, and stops the decision from being reopened without new information.

## Pre-mortems

A **pre-mortem** is a review technique you can run alone or with the team. Imagine it's a year from now and the project failed badly. Write down why. Then add a mitigation for the top few causes to the design.

For the notification feature, a pre-mortem might produce:

- "A marketing campaign filled the queue and password-reset emails arrived an hour late." Mitigation: separate queues for urgent and bulk messages ([Notifications](info:notifications)).
- "The SMS provider was down for six hours and we had no fallback." Mitigation: circuit breaker and a second provider, or email fallback for critical messages.
- "Costs tripled because a bug sent every SMS three times." Mitigation: idempotency keys and a per-user daily cap, with an alert on spend.

It works because imagining a concrete failure unlocks knowledge people wouldn't volunteer in a "does anyone see problems?" round.

## Learning from other people's designs

Two sources teach review skills fast:

- **Incident reports.** Each one is a design review in hindsight. For every incident you read, ask: "which review question would have caught this?" [Incident case studies](info:incident-case-studies) collects several.
- **Engineering blogs and papers** about systems you now understand: Dynamo, Kafka, Raft, Spanner. Compare their choices with the reasoning in this tutorial's designs, and notice the requirements that made them choose differently.

## Anti-patterns

- **Resume-driven design:** a new technology because it's interesting, not because the requirements need it.
- **Designing for scale you don't have**, while ignoring the scale you do.
- **No alternatives**, or a straw-man alternative nobody would pick.
- **Hand-waving the hard part:** "we'll use consensus", "we'll make it exactly once".
- **No rollback plan.**
- **Reviews that only comment on formatting.**
- **Decisions made in hallways** and never written down.

## Summary

- For bigger changes, put the decision and the ask at the top, back the motivation with evidence, and add numbers, security, rollout and rollback, success metrics and open questions.
- Review with a checklist, then judgment; most real problems hide in failure handling and data ownership.
- Good critique names a scenario and its consequence, labels severity (blocking, important, suggestion), and offers a way out.
- Receive critique by collecting first, asking for the failure scenario, and disagreeing with evidence.
- Record the decisions that came out of a review as ADRs, and use pre-mortems and incident reports to find failures before they happen.
