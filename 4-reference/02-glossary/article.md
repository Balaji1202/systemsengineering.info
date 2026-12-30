# Glossary

The terms used across this tutorial, from A to Z. Each one links to the article that teaches it. Definitions are short on purpose: follow the link for the full story. Terms that the sibling tutorials teach link there.

## A

**[ADR](info:maintainability-adr)** (architecture decision record): a short document that records one design decision, its context and its consequences, so later readers know why.

**[Approval gate](info:action-agent)**: a point where an agent's proposed action waits for a human decision before it runs. See also [approvals](https://balaji1202.github.io/aiengineering.info/approvals.html) in aiengineering.info.

**[At-least-once delivery](info:delivery-semantics)**: a message is delivered one or more times, never zero; consumers must tolerate duplicates. Compare *at-most-once* and *exactly-once*.

**[Authentication and authorization](info:authn-authz)**: proving who a caller is, and deciding what that caller may do. Separate questions, often confused.

**[Autoscaling](info:resources-autoscaling)**: adding or removing instances automatically based on load, within limits you set.

## B

**[Backpressure](info:websockets-backpressure)**: a slow consumer signaling a fast producer to slow down, instead of letting buffers grow until memory runs out.

**[Blue/green deployment](info:deployment-strategies)**: running the new version beside the old one and switching traffic at once, with the old one kept for instant rollback.

**[Bloom filter](info:web-crawler)**: a compact probabilistic set that answers "definitely not present" or "probably present", used to skip work such as re-crawling known URLs.

**[BM25](info:full-text-search)**: the standard keyword-relevance formula: rare terms count more, repeated terms count less each time, long documents are normalized.

**[B-tree index](info:indexes)**: the default database index, a balanced tree that keeps keys sorted so lookups and range scans take a few page reads.

**[Build once, promote](info:build-once-promote)**: building one artifact (a container image) and moving that same artifact through test, staging and production.

## C

**[C10k problem](info:c10k)**: serving ten thousand concurrent connections on one machine, the problem that led to event loops and, later, cheap threads.

**[Cache-aside](info:caching-patterns)**: the application reads the cache, and on a miss reads the database and fills the cache itself.

**[CAP theorem](info:cap-pacelc)**: during a network partition, a replicated system must choose between consistency and availability. See also *PACELC*.

**[Capacity planning](info:capacity-planning)**: predicting when load will exceed what the system can handle, from measured limits and growth.

**[cgroups](info:cgroups)**: the Linux kernel feature that limits and accounts for a group of processes' CPU, memory and I/O; the basis of container resource limits.

**[Choreography and orchestration](info:choreography-orchestration)**: services reacting to each other's events, versus one coordinator telling each service what to do.

**[Circuit breaker](info:reliability-patterns)**: stops calling a failing dependency for a while after too many errors, so failures are fast and the dependency can recover.

**[Clock skew](info:clocks)**: the difference between two machines' clocks; why wall-clock timestamps can't order events across machines reliably.

**[Connection pool](info:connection-pooling)**: a fixed set of open database connections shared by many requests, because opening a connection is slow and the database can handle only so many.

**[Consensus](info:consensus)**: getting several machines to agree on a value, or a sequence of values, despite failures.

**[Consistency model](info:consistency-models)**: the guarantees a system gives about what reads can return after writes, from linearizable to eventual.

**[Consistent hashing](info:consistent-hashing)**: assigning keys to nodes on a hash ring so that adding or removing a node moves only a small fraction of keys.

**[Consumer group](info:consumer-groups)**: a set of consumers sharing a topic's partitions, each partition read by one member at a time.

**[Container image](info:container-images)**: a layered, immutable file system plus metadata from which containers start.

**[CQRS](info:cqrs-event-sourcing)** (command query responsibility segregation): separate models for writing and for reading, usually connected by events.

**[CSRF](info:sessions-csrf)** (cross-site request forgery): a malicious site making the browser send an authenticated request to yours.

**[CTE](info:subqueries-ctes)** (common table expression): a named subquery in a `WITH` clause that makes long SQL readable.

## D

**[Data model](info:data-models)**: how data is structured and related: relational, document or graph, each with different strengths.

**[Dead-letter queue](info:message-queues)**: where messages go after failing too many times, so they stop blocking the queue and can be inspected.

**[Deadlock](info:locks-deadlocks)**: two transactions each waiting for a lock the other holds; the database detects it and aborts one.

**[Delivery semantics](info:delivery-semantics)**: at-most-once, at-least-once, or effectively exactly-once processing of messages.

**[Design document](info:design-docs)**: a written proposal (often called an RFC) with context, goals, design, alternatives and risks, reviewed before building.

## E

**[Egress control](info:egress-control)**: restricting which destinations a service or sandbox can reach on the network.

**[Encoding](info:encoding)**: how data is turned into bytes (JSON, Protocol Buffers, Avro), and how that choice affects size, speed and schema evolution.

**[Error budget](info:slos)**: the amount of unreliability an SLO allows (for 99.9%, about 43 minutes a month), spent on releases and incidents.

**[Estimation](info:estimation)**: back-of-the-envelope arithmetic (requests per second, storage, bandwidth) that decides which design is needed.

**[Eval gate](info:eval-platform)**: a CI check that compares a candidate AI system with a baseline on a test set and blocks regressions.

**[Event sourcing](info:cqrs-event-sourcing)**: storing every change as an immutable event and deriving current state by replaying them.

**[Event loop](info:threads-event-loops)**: one thread handling many connections by reacting to readiness events instead of blocking.

## F

**[Failover](info:failover-split-brain)**: promoting a replica to replace a failed leader.

**[Fan-out on write](info:news-feed)**: copying each new post into every follower's feed when it's written, so reading a feed is cheap.

**[Feature flag](info:ship-behind-a-flag)**: a runtime switch that turns code on for some or all users, separating deployment from release.

**[Fencing token](info:process-pauses-fencing)**: an increasing number issued with a lock or lease, so a storage system can reject writes from a holder whose lease expired.

**[fsync](info:crash-safety)**: the system call that forces written data to stable storage; the expensive step of a durable write.

## G

**[Garbage collection pause](info:garbage-collection)**: time when the JVM stops or slows application threads to reclaim memory; a common source of tail latency.

**[Geohash](info:nearby-search)**: encoding a latitude and longitude as a string whose prefixes are nearby areas, used for proximity search.

## H

**[Hedged request](info:tail-latency)**: sending a second copy of a slow request to another replica and using whichever answers first.

**[HNSW](info:vector-indexes)** (hierarchical navigable small world): the common approximate nearest-neighbor index for vectors, a layered graph walked greedily.

**[Hot partition](info:partitioning)**: one partition receiving far more traffic than the others, usually because of a skewed key.

**[Hybrid search](info:hybrid-search)**: combining keyword and vector search results, often with reciprocal rank fusion.

## I

**[IAM](info:iam)** (identity and access management): a cloud's system of identities, roles and policies that decides which workload may call which API.

**[Idempotency key](info:reliability-patterns)**: a unique id sent with a request so that retries of it have the effect of one request.

**[Idempotent producer](info:idempotent-producers)**: a Kafka producer whose retries don't create duplicate records in a partition.

**[Ingestion pipeline](info:ingestion-pipelines)**: the path that fetches, parses, chunks, embeds and indexes documents for search.

**[Isolation level](info:isolation)**: how much concurrent transactions can see of each other: read committed, repeatable read, serializable.

## J

**[Jepsen](info:jepsen)**: Kyle Kingsbury's testing approach and published analyses that check distributed databases' claims under faults.

**[Job worker](info:job-worker)**: a process that takes jobs from a queue or table and runs them, with retries and failure handling.

**[JWT validation](info:jwt-validation)**: checking a JSON Web Token's signature, issuer, audience and expiry before trusting its claims.

## K

**[Kubernetes](info:kubernetes)**: a system that runs containers on a cluster, keeping the running state matching a declared desired state.

## L

**[Leader election](info:leader-election)**: choosing one node to coordinate, and choosing a new one when it fails.

**[Lease](info:workers-leases)**: a lock with an expiry time, so work held by a crashed worker becomes available again.

**[Lethal trifecta](info:ai-assistant-platform)**: an agent with private data, untrusted content and a way to communicate externally; the combination prompt injection exploits.

**[Linearizability](info:consistency-models)**: the strongest single-object consistency: every operation appears to happen at one instant between its start and end.

**[Little's law](info:latency-throughput-queueing)**: items in a system = arrival rate × time each spends in it.

**[LLM gateway](info:llm-gateway)**: a central service through which all model calls pass, for keys, routing, quotas, cost and logging.

**[Log](info:log-abstraction)**: an append-only, ordered sequence of records; the abstraction under databases, Kafka and consensus.

**[LSM tree](info:lsm-engine)** (log-structured merge tree): a storage engine that buffers writes in memory, flushes sorted files and merges them in the background.

## M

**[Message queue](info:message-queues)**: a buffer between producers and consumers that lets them work at different speeds and survive each other's restarts.

**[mTLS](info:mtls)** (mutual TLS): TLS where both client and server present certificates, so each authenticates the other.

**[MVCC](info:postgres-storage)** (multi-version concurrency control): keeping several versions of a row so readers don't block writers.

## N

**[N+1 queries](info:n-plus-one)**: one query for a list followed by one more per item; the most common database performance bug.

**[Namespaces](info:namespaces)**: the Linux kernel feature that gives a process its own view of process ids, network, mounts and more; the isolation half of containers.

## O

**[OAuth 2.0 with PKCE](info:oauth-pkce)**: the standard way for an app to get a token to act on a user's behalf, with PKCE protecting the authorization code.

**[OIDC](info:oidc)** (OpenID Connect): an identity layer on OAuth 2.0 that tells the app who the user is, with an ID token.

**[OLTP and OLAP](info:oltp-olap)**: many small transactions on current data, versus large analytical scans over history.

**[Outbox](info:outbox)**: writing an event into a table in the same transaction as the data change, and publishing it afterward, so the two can't disagree.

## P

**[PACELC](info:cap-pacelc)**: an extension of CAP: during a Partition choose Availability or Consistency, Else choose Latency or Consistency.

**[Partition (Kafka)](info:partitions-keys)**: an ordered shard of a topic; records with the same key go to the same partition and stay in order.

**[Partitioning](info:partitioning)** (sharding): splitting data across machines by key, so each holds and serves a part.

**[Percentile](info:scalability-percentiles)**: the value below which a given share of measurements fall; p99 latency is what the slowest 1% of requests exceed.

**[Pre-filtering](info:retrieval-access-control)**: applying a user's permissions inside a search, before ranking, so unauthorized documents never compete for the top results.

**[Probe](info:probes-rollouts)**: a Kubernetes check (startup, readiness, liveness) that decides whether a container gets traffic or is restarted.

**[Profiling](info:profiling-jfr)**: recording where a program spends CPU time, allocates memory or waits, for example with Java Flight Recorder.

**[Prompt injection](https://balaji1202.github.io/aiengineering.info/prompt-injection.html)**: instructions hidden in content a model reads, trying to make it act against its user.

## Q

**[Query plan](info:query-plans)**: the steps the database chooses to execute a query, shown by `EXPLAIN`.

**[Quorum](info:raft)**: a majority of nodes; agreement by a quorum survives the failure of the minority.

## R

**[Raft](info:raft)**: a consensus algorithm built for understandability: leader election, log replication and safety rules.

**[Rate limiting](info:rate-limiting)**: capping how many requests a client may make in a time window, for example with a token bucket.

**[Read-your-writes](info:read-consistency)**: a guarantee that a user always sees their own earlier writes, even when reading from replicas.

**[RED metrics](info:observability-red)**: rate, errors and duration per endpoint, the minimum useful service dashboard.

**[Replication lag](info:replication)**: how far a replica is behind its leader; the cause of stale reads.

**[Reciprocal rank fusion](info:hybrid-search)**: merging ranked lists by summing 1 / (k + rank) for each item, ignoring the incomparable raw scores.

**[Runbook](info:runbooks-on-call)**: step-by-step instructions for diagnosing and fixing a known alert.

## S

**[Saga](info:sagas)**: a multi-step business transaction made of local transactions, with compensating actions to undo completed steps on failure.

**[Sandbox](info:sandboxing)**: an isolated environment for running untrusted code, with limited file system, network and resources.

**[Schema evolution](info:event-schemas)**: changing the shape of events or messages without breaking existing producers and consumers.

**[Secrets management](info:secrets-management)**: storing, distributing and rotating credentials outside source code and images.

**[Semantic caching](info:semantic-caching)**: reusing an answer for a question whose embedding is close to an earlier one; saves calls and risks wrong answers.

**[Server-sent events](info:server-sent-events)**: a one-way stream of events from server to browser over HTTP, with automatic reconnection.

**[SKIP LOCKED](info:job-worker)**: a Postgres row-locking option that lets several workers claim different jobs from one table without waiting for each other.

**[SLO](info:slos)** (service level objective): a target for a measured indicator (the SLI), such as 99.9% of requests succeeding over 30 days.

**[Split brain](info:failover-split-brain)**: two nodes both believing they're the leader and accepting writes.

**[SSO, SAML and SCIM](info:sso-saml-scim)**: single sign-on for company users, an older XML protocol for it, and a protocol for provisioning and removing their accounts.

**[SSRF](info:injection-ssrf)** (server-side request forgery): tricking a server into fetching a URL an attacker chose, often an internal one.

**[Stream processing](info:stream-processing)**: computing results continuously over unbounded event streams, with windows and state.

**[Supply chain security](info:supply-chain)**: protecting the dependencies, build system and artifacts your software is made from.

**[Syscall](info:processes-syscalls)**: a program's request to the operating system kernel, such as `read`, `write` or `accept`.

## T

**[Tail latency](info:tail-latency)**: the slow end of the latency distribution (p99 and above), which grows when one request waits for many others.

**[Tenant isolation](info:tenant-isolation)**: keeping each customer's data, performance and failures separate in a shared system.

**[Terraform](info:terraform)**: a tool that creates and changes cloud infrastructure from declarative configuration files and a state file.

**[Threat model](info:threat-modeling)**: a structured list of what you protect, from whom, how it could be attacked, and what you do about it.

**[Thundering herd](info:caching-patterns)**: many requests hitting the database at once when a popular cache entry expires.

**[Token bucket](info:rate-limiting)**: a rate-limiting algorithm where requests spend tokens that refill at a steady rate, allowing short bursts.

## V

**[Vector index](info:vector-indexes)**: an index for finding the nearest vectors to a query vector quickly, usually approximately.

**[VPC](info:vpcs)** (virtual private cloud): a private network in a cloud, with subnets, routing and firewall rules you control.

## W

**[WAL](info:crash-safety)** (write-ahead log): a log where changes are written and flushed before the data files, so a crash can be recovered by replaying it.

**[Webhook](info:webhooks)**: an HTTP request a service sends to your URL when something happens, instead of you polling for it.

**[Window function](info:window-functions)**: a SQL function computed over a set of rows related to the current one, such as a running total or a rank.

**[Workflow engine](info:workflow-engines)**: a system that runs long, multi-step processes durably, resuming them after crashes from recorded progress.

**[Write skew](info:isolation)**: an anomaly where two transactions read the same data, make disjoint writes, and together break a rule neither broke alone.
