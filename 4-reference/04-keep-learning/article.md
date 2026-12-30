# Keep learning

You've reached the end of the course. You can read a query plan, reason about an isolation anomaly, explain why a lease needs a fencing token, size a system on the back of an envelope, and design an AI platform whose security boundary is the user's identity rather than a prompt. That's a real foundation. It's also a starting point: systems engineering is learned mostly on the job, from systems that broke in ways nobody predicted.

This page is about how to keep going on your own. None of it needs permission or a budget. It needs a habit.

## The loop

Most of what this course did can be described as one loop, and you can keep running it without the course:

1. **Read** how a real system works, or how it failed.
2. **Build** a small version of the idea and run it.
3. **Measure** what it does, and break it on purpose.
4. **Write down** what you learned and what you'd decide differently.

Reading alone fades within weeks. Building without reading reinvents old mistakes. Measuring is what turns "I think" into "I saw". And writing is what makes it stick and gives you something to point to later. The rest of this page is ideas for each step.

## Read postmortems

A **postmortem** (also called an incident review or post-incident report) is a company's write-up of an outage: what happened, how it was detected, why it happened, and what they changed. Good ones are the most concentrated systems education available, because each one is a real system meeting a failure mode that its designers didn't fully expect.

Where to find them:

- Many infrastructure companies publish detailed incident write-ups on their engineering blogs. Cloud providers publish summaries of major events (AWS, for example, keeps a page of post-event summaries).
- Dan Luu maintains a long, categorized list of public postmortems on GitHub (`danluu/post-mortems`), which is a good place to start reading.
- [Incident case studies](info:incident-case-studies) in this course walks through several in the course's own terms.

How to read one so that it teaches you something:

- **Before reading the cause, guess it.** Read the symptoms and the timeline, stop, and write down your hypothesis. Then compare. This is exactly the skill you use on call.
- **Map it to the course.** Most outages are a handful of patterns in new clothes: a retry storm, a cache that went cold, a configuration change rolled out everywhere at once, a dependency nobody knew was critical, a clock or a lease that didn't mean what someone assumed, an expired certificate. Name the pattern and link it to the article that teaches it.
- **Look at detection and recovery, not just the cause.** How long until someone noticed? What alert fired, or didn't? Why did recovery take as long as it did? Those answers are usually more useful than the trigger, which is often mundane.
- **Ask what you'd change in your own system.** One postmortem a week, with one concrete takeaway each, adds up fast.

Engineering blogs that explain *how* a system works (a database's storage engine, a company's job scheduler, how a feature was migrated without downtime) are the other half. Read them the same way: predict, compare, map to what you know.

## Read papers

Many of the ideas in this course started as research papers, and several are very readable: Lamport's "Time, Clocks, and the Ordering of Events in a Distributed System", the Raft paper ("In Search of an Understandable Consensus Algorithm" by Ongaro and Ousterhout), Amazon's Dynamo paper, Google's papers on the Google File System, MapReduce, Bigtable and Spanner, and Dean and Barroso's "The Tail at Scale". You've already met the ideas; reading the originals shows you the reasoning, the alternatives they rejected, and the assumptions they made about their environment.

Papers are not read like blog posts, top to bottom in one go. S. Keshav's short "How to Read a Paper" describes a **three-pass method** that works well:

1. **First pass, a few minutes.** Read the title, abstract, introduction, section headings and conclusion. Glance at the figures. Decide: what problem does it solve, what kind of paper is it (a new system, a measurement study, a proof), and is it worth a second pass?
2. **Second pass, an hour or so.** Read the paper, skipping proofs and details. Study the figures and graphs: what's on the axes, what's being compared, is the comparison fair? Note the references you'd want to follow. Afterward you should be able to summarize the main argument to someone else.
3. **Third pass, when it matters.** Re-create the paper in your head, or in code: make the same assumptions and work out how you'd have done it. This is where you find the hidden assumptions and the weak spots, and it's what you'd do before relying on the idea in a design.

Most papers deserve only the first pass. A few deserve all three. Some practical advice:

- **Read with a question.** "How does Spanner get externally consistent reads?" focuses you far better than "read the Spanner paper".
- **Check the environment.** A design that assumes a datacenter network with synchronized clocks may not carry over to your setup. The course's [clocks](info:clocks) and [unreliable networks](info:unreliable-networks) articles are a good checklist.
- **Find a reading group, or start one.** The Papers We Love community and its GitHub repository of papers are a good source of what to read and how others discuss it. Two colleagues and a paper every two weeks is enough.

[Further reading](info:further-reading) lists the books and papers this course recommends by topic.

## Build small versions of systems

The deepest understanding in this course came from building: a [TCP server with an HTTP parser](info:tcp-server-http-parser), a [job worker](info:job-worker) with leases, and, if you took the deep dives, an [LSM storage engine](info:lsm-engine), a [Raft key-value store](info:raft-kv-store) and a [container runtime](info:container-runtime). None of them would survive production. All of them taught you why the production versions are shaped the way they are.

Keep doing that. Ideas for next builds, each a weekend or two:

- A **write-ahead log** with group commit, and a crash test that kills the process at random points and checks nothing acknowledged was lost.
- A **B-tree** on disk with fixed-size pages, to compare with your LSM engine on the same workload.
- A **consistent-hashing** cache cluster of three processes, then add and remove a node while a load generator runs, and measure the hit rate.
- A **message log** with partitions and consumer offsets, a tiny version of what [the log abstraction](info:log-abstraction) describes.
- A **webhook delivery service** with retries, signing, circuit breakers and a delivery log ([webhooks](info:webhooks)).
- An **LLM gateway** with per-tenant budgets, fallbacks and caching, after [the LLM gateway design](info:llm-gateway).

Rules that make these builds worth the time:

- **Keep them small.** A few hundred lines. The goal is one idea, clearly seen.
- **Measure.** Each build should produce a number you didn't know before: throughput, p99 latency, recovery time, hit rate.
- **Break them on purpose.** Kill processes, drop and delay packets, fill disks, skew clocks. Failure behavior is the interesting part ([fault injection](info:fault-injection) shows a systematic way).
- **Compare with the real thing.** After building your version, read how Postgres, Redis or Kafka does it. You'll understand their code and docs far better now, and you'll see what you missed.

If you want structured labs, MIT's graduate distributed systems course (6.5840, formerly 6.824) publishes its lab assignments, which build Raft and a sharded key-value store. They're in Go; the ideas carry over to Java directly.

## Contribute to open source

The systems you used in this course, Postgres, Redis, Kafka, the JDK and the Java libraries around them, are open source. Contributing to infrastructure projects is one of the best ways to learn how real systems are engineered, because you get your work reviewed by people who've maintained them for years.

You don't start by rewriting the query planner. Good first contributions:

- **Documentation.** If something confused you, fix the docs. Maintainers value this and the review teaches you the project's conventions.
- **Reproducing bugs.** Take an open issue, write a minimal reproduction, and post it. This alone is very helpful, and you learn the code by tracing the bug.
- **Tests.** Projects always want more test coverage, especially for edge cases and failure paths.
- **Small fixes** in areas you've been reading, once you know the project's process.

Pick a project you actually use, read its contribution guide, and lurk on its issue tracker and mailing list or forum for a while before contributing. Large projects have their own review culture: Postgres, for example, works through its mailing lists and commitfests rather than pull requests. Respect the maintainers' time: small, well-described changes get reviewed; big unannounced ones don't.

## Keep a design journal

A **design journal** is a running document (a folder of Markdown files is fine) where you write down technical decisions and what came of them. It's the personal version of the [architecture decision records](info:maintainability-adr) and [design docs](info:design-docs) from this course.

Each entry is short:

- **Context.** What problem, what constraints, what numbers.
- **Options.** The two or three serious alternatives, with their trade-offs.
- **Decision.** What you chose and why.
- **Later.** Come back after a month or a quarter: what happened? Was the estimate right? Which risk materialized, and which didn't?

The "later" part is what makes it a learning tool. Without it, you remember your decisions as better than they were. With it, you build calibration: a feel for how wrong your estimates tend to be, which risks deserve attention, and which ones you can usually ignore. That calibration is a large part of what people mean by senior judgment.

Postmortems you've read, builds you've done and papers you've studied can go in the same journal. Over a year, it becomes your own reference, organized the way you think.

## Practice system design with the method

Part 3 taught a method: [the design conversation](info:design-conversation) (requirements, numbers, the core decision, architecture, deep dives, failure modes, trade-offs), [estimation](info:estimation) and [design docs](info:design-docs). Like any method, it only becomes fluent with practice.

Ways to practice:

- **Redo the designs with a twist.** Take [the URL shortener](info:url-shortener) and make it multi-region with a 50 ms p99 everywhere. Take [the notification system](info:notifications) and add a per-tenant budget and quiet hours. Take [the RAG support bot](info:rag-support-bot) and make it serve 2,000 tenants with strict isolation. A changed constraint forces a changed decision, which is the skill.
- **Design systems you use.** How would you build your team's CI system, a ride-sharing app's dispatch, the search box of the docs site you read every day? Then look for how they actually did it; many companies have written about their architecture.
- **Time-box it.** Forty-five minutes, on paper or a whiteboard, out loud. Then review it against the method's checklist: did you estimate, name the core decision, cover failure modes?
- **Practice with someone.** Take turns being the interviewer who keeps asking "what happens when this fails?" Explaining under questioning shows you what you don't understand yet.
- **Write some of them up** as one-page design docs in your journal. Writing exposes gaps that talking hides.

## Where to go next

This course is one of several tutorials by the same author. [The path](https://balaji1202.github.io/productengineering.info/the-path.html) shows all of them and one order to read them in. The natural next steps from here:

- **[aiengineering.info](https://balaji1202.github.io/aiengineering.info/)** goes deeper into the AI side that this course treated as a client of the systems: model APIs, retrieval, agents, evaluations, and running agents reliably in production. If you skipped parts of it, the systems you now understand make those parts easier; if you finished it, re-read its production chapters with this course's lens on queues, leases, limits and isolation.
- **[career.info](https://balaji1202.github.io/career.info/)** covers what this course deliberately left out: how to turn these skills into a role. Moving toward backend and platform work, making technical proposals at work, interviewing (including system design interviews), and growing in the job.
- **[java.info](https://balaji1202.github.io/java.info/)** remains the reference for the language and the Spring ecosystem the examples here were written in.

And this course itself stays useful as a reference. The [latency numbers](info:latency-numbers) and the [glossary](info:glossary) are meant to be revisited, and the articles are short enough to re-read the week you need them.

## Summary

- Keep running the loop: read, build, measure, write down.
- Read postmortems actively: guess the cause, map it to a known pattern, study detection and recovery, and take one change for your own system.
- Read papers in passes: a quick first pass for most, a careful second pass for some, a re-creation for the few you'll rely on.
- Build small versions of systems, measure them, break them on purpose, then compare with the real implementation.
- Contribute to the open-source systems you use, starting with docs, bug reproductions and tests.
- Keep a design journal with a "later" section, which builds calibration.
- Practice system design with the Part 3 method, changing one constraint at a time.
- Continue with aiengineering.info for the AI side and career.info for turning these skills into a role.
