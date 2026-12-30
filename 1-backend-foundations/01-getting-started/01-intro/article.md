# An introduction to systems engineering

A customer taps "Place order" and, a moment later, sees a confirmation. In between, a server parsed the request, a database found the rows, a cache saved it the trouble, and a queue handed the slow part to a worker. On a good day you never think about any of it. On a bad day the request takes eight seconds, the same payment is charged twice, or the whole page fails because one service in another region is down.

This tutorial is about the part behind the API: how it works, how it fails, and how to design it so it keeps working. By the end you'll be able to build a backend service, run it in production, explain what happens to a request at every layer, and design larger systems on a whiteboard, including the AI systems that are now part of most products.

## What a systems engineer does

A **systems engineer** (you'll also hear backend engineer, platform engineer, or infrastructure engineer, with overlapping meanings) builds and runs the services and data stores that applications depend on. The work looks like this:

- **Storing data correctly.** Choosing a schema, writing the queries, knowing what a transaction guarantees and what it doesn't.
- **Serving requests fast.** Understanding what a server does between receiving bytes and sending a response, and where the time goes.
- **Surviving failure.** Machines crash, networks drop packets, and dependencies time out. Retries, timeouts, idempotency, replication, and consensus exist because of that.
- **Scaling.** Caches, queues, partitioning, and replicas, and knowing which one a given problem actually needs.
- **Operating.** Containers, deployments, metrics, alerts, on-call, and incidents.
- **Designing.** Turning a vague requirement ("let users chat with their documents") into components, data flows, and trade-offs that other people can review.

The next articles go further: [The systems engineer's role](info:systems-engineer-role) describes how experienced engineers think about this work.

## Who this tutorial is for

You can program in Java at the level of the first two parts of [java.info](https://balaji1202.github.io/java.info/): the language itself, and a simple REST service that reads and writes a database. You know what HTTP, JSON, and a database are. You don't yet know what a write-ahead log, an isolation anomaly, a fencing token, or a consumer group is. That's fine: each of those gets its own article.

All examples are in **Java 25**, using the JDK wherever possible and a library only when the article is about that library (the PostgreSQL JDBC driver, Jedis for Redis, the Kafka client). The services you'll run (PostgreSQL 18, Redis 8, Kafka 4) run in Docker.

## Related tutorials

Two sibling tutorials are optional companions. [java.info](https://balaji1202.github.io/java.info/) covers the Java language and the everyday backend stack in more depth, and [aiengineering.info](https://balaji1202.github.io/aiengineering.info/) covers the LLM side of AI products: model APIs, retrieval, agents, and evals. Where a topic belongs there, such as [JDBC](https://balaji1202.github.io/java.info/jdbc.html) or embeddings, articles here link to it and keep only the systems side.

## How the tutorial is organized

There are four parts. Each article is short, introduces one idea, builds on the ones before it, and has runnable examples. Most end with tasks.

**Part 1: Backend foundations.** What happens under a single request. It starts with [SQL](info:select-basics) from zero, then goes down a level: [processes and system calls](info:processes-syscalls), DNS, TCP, TLS and HTTP, and how servers handle many connections at once. Then database internals: [how PostgreSQL stores rows](info:postgres-storage), indexes, query plans, isolation levels, locks, and crash safety. Then [Redis](info:redis), caching patterns, message queues, rate limiting, and reliability patterns. The part ends with a project: you [design](info:capstone-rfc), build, containerize, observe, and [load-test](info:load-test) a production-style service.

**Part 2: Distributed systems in production.** What changes when there's more than one machine. Data models and storage engines, [replication](info:replication) and partitioning, clocks, consensus and [Raft](info:raft), with an optional series of deep dives in which you build a [Raft key-value store](info:raft-kv-store) and break it on purpose. Then event streaming with Kafka, real-time delivery, containers and Kubernetes, security, cloud infrastructure, search infrastructure for AI retrieval, [performance](info:latency-throughput-queueing) work driven by measurement, and finally multi-tenancy and integrations: keeping customers' data apart, holding OAuth tokens for other services, webhooks, and living within other APIs' rate limits ([Tenant isolation](info:tenant-isolation)).

**Part 3: System design.** A method for [design conversations](info:design-conversation), [estimation](info:estimation), and design documents, followed by twelve classic designs (from a [URL shortener](info:url-shortener) to a metrics pipeline) and six AI system designs (from an [AI assistant platform](info:ai-assistant-platform) to an eval platform). Each design ends with a version you could present in a 45-minute design discussion, so the part doubles as preparation for system design interviews.

**Part 4: Reference.** [Latency numbers](info:latency-numbers), a [glossary](info:glossary), [further reading](info:further-reading), and how to [keep learning](info:keep-learning) once you've finished.

Parts 1 and 2 teach you how systems work. Part 3 teaches you to design them and to explain your design to others.

## The running example: an online shop

Most examples use one small business: an online home-goods shop with customers, products, orders, order items, and payments. You'll query it in the SQL chapter, store it in PostgreSQL, cache it in Redis, push its events through a queue, and design larger versions of it in Part 3. Using one domain means you spend your attention on the technique, not on a new set of tables each time.

## How to use this tutorial

- **Read in order**, at least through Part 1. Later articles assume earlier ones and link back rather than repeating them.
- **Run the code.** Every example is meant to run as shown, and the output shown is what it printed. Change it and see what happens.
- **Do the tasks before reading the solution.** Write your answer, even a rough one, then compare. Trying to answer first is where most of the learning happens; reading the solution straight away feels productive and teaches much less.
- **Explain it back.** After an article, try to explain its main idea in a few sentences to a colleague, or in writing. If you can't, reread the part you skipped.
- **Skip deep dives if you like.** Some articles are marked as **deep dives**: optional depth, such as building Raft or a storage engine yourself. The baseline path is complete without them: nothing else depends on them, so you can skip them on a first pass and come back later.
- **Measure on your machine.** Where an article shows timings, they're from one run on one laptop. Yours will differ. The shape of the result (ten times faster, twice as slow) is what matters, and the articles show you how to measure it yourself.

## What this tutorial is not

- **Not a Java tutorial.** That's [java.info](https://balaji1202.github.io/java.info/).
- **Not an LLM tutorial.** Prompts, tools, and agents are [aiengineering.info](https://balaji1202.github.io/aiengineering.info/). Here, AI systems appear as systems: services, data, queues, and failure modes.
- **Not a tour of cloud products.** We use PostgreSQL, Redis, Kafka, Docker, and Kubernetes because they're open and run on a laptop. The ideas carry over to the managed versions.
- **Not a list of answers to memorize.** System design has no single right answer. You'll learn to reason about trade-offs, which is what both production work and design interviews actually test.

## Summary

- Systems engineering is the work behind the API: storing data, serving requests, surviving failure, scaling, operating, and designing.
- The tutorial assumes you can program in Java and build a simple REST service that uses a database.
- Part 1 covers backend foundations and ends with a production service; Part 2 covers distributed systems in production; Part 3 covers system design, including AI systems; Part 4 is reference.
- Read in order, run the code, do the tasks before the solutions, and measure on your own machine.
