# Further reading

This tutorial is a path through a large field. The books, papers and courses below go deeper, and most of the ideas in it came from them. Each entry says in one line why it's worth your time. Nobody reads all of it: pick the area you work in, and read the one or two items at the top of that section.

Editions and links change; the titles and authors below are enough to find each one.

## Start here

- **Martin Kleppmann, *Designing Data-Intensive Applications*** (O'Reilly, 2017). The single best book on how databases, replication, partitioning, transactions, consensus and streams really work, and the backbone of Part 2. A second edition, co-written with Chris Riccomini, updates it; prefer it if it's available to you.
- **Google, *Site Reliability Engineering*** (2016) and ***The Site Reliability Workbook*** (2018), free at sre.google. Where SLOs, error budgets, on-call and blameless postmortems were written down; the workbook shows how to apply them outside Google.
- **Alex Petrov, *Database Internals*** (O'Reilly, 2019). B-trees, LSM trees, recovery and distributed database algorithms, in more depth than DDIA, for when you want to know how the storage engine works.

## Databases and storage

- **PostgreSQL documentation**, especially the chapters on concurrency control, indexes, the write-ahead log and `EXPLAIN`. Unusually clear official documentation; the definitive source for everything Part 1 does with Postgres.
- **Hironobu Suzuki, *The Internals of PostgreSQL*** (free online). Page layout, MVCC, vacuum and WAL with diagrams; the next step after [Postgres storage](info:postgres-storage).
- **Markus Winand, *Use the Index, Luke*** (free online). How indexes and query plans really behave, across databases, written for application developers.
- **Hal Berenson et al., "A Critique of ANSI SQL Isolation Levels"** (SIGMOD 1995). The paper that defined snapshot isolation and anomalies like write skew; short and still the clearest treatment.
- **Joseph Hellerstein, Michael Stonebraker and James Hamilton, "Architecture of a Database System"** (2007). How a relational database is put together, process model to storage, in one long paper.
- **Patrick O'Neil et al., "The Log-Structured Merge-Tree"** (1996). The origin of the LSM tree behind RocksDB, Cassandra and many others.
- **CMU 15-445/645, Database Systems** (Andy Pavlo; lectures free online). A full university course on building a database, with recorded lectures.

## Distributed systems

- **Diego Ongaro and John Ousterhout, "In Search of an Understandable Consensus Algorithm"** (USENIX ATC 2014). The Raft paper: readable, precise, and the basis of the Raft chapter. Ongaro's PhD thesis fills in membership changes and log compaction.
- **raft.github.io**. The Raft visualization and a list of implementations; watch an election before reading the code.
- **Leslie Lamport, "Time, Clocks, and the Ordering of Events in a Distributed System"** (1978). Logical clocks and happened-before; the foundation of reasoning about order without synchronized clocks.
- **Leslie Lamport, "Paxos Made Simple"** (2001). The classic consensus algorithm in ten pages; read it after Raft to see the same problem solved differently.
- **Fischer, Lynch and Paterson, "Impossibility of Distributed Consensus with One Faulty Process"** (1985). The FLP result: why every practical consensus algorithm relies on timeouts.
- **Eric Brewer, "CAP Twelve Years Later: How the 'Rules' Have Changed"** (IEEE Computer, 2012) and **Daniel Abadi, "Consistency Tradeoffs in Modern Distributed Database System Design"** (2012). CAP from its author, clarified, and the PACELC extension.
- **Giuseppe DeCandia et al., "Dynamo: Amazon's Highly Available Key-value Store"** (SOSP 2007). Consistent hashing, quorums, vector clocks and hinted handoff in one production design.
- **James Corbett et al., "Spanner: Google's Globally-Distributed Database"** (OSDI 2012). How synchronized clocks with bounded uncertainty make global transactions possible.
- **Mike Burrows, "The Chubby Lock Service for Loosely-Coupled Distributed Systems"** (OSDI 2006). A lock service built on Paxos, and an honest account of how people actually used it.
- **Jepsen analyses** (jepsen.io/analyses, Kyle Kingsbury). Real databases tested under partitions and clock faults, with the bugs found. The best way to learn to distrust a consistency claim; read two or three in full.
- **Roberto Vitillo, *Understanding Distributed Systems*** (2nd edition, 2022). A short, practical overview for engineers who build services rather than databases.
- **Martin Kleppmann, Distributed Systems lecture course** (University of Cambridge; videos and notes free online). Eight hours of lectures covering clocks, broadcast, replication and consensus.
- **MIT 6.5840 Distributed Systems** (formerly 6.824; lectures and labs online). The labs build Raft and a sharded key-value store; they're in Go, but the papers and lectures are language-independent.

## Events and streaming

- **Jay Kreps, "The Log: What every software engineer should know about real-time data's unifying abstraction"** (2013). The essay that explains why a log sits at the center of databases, replication and streaming.
- **Jay Kreps, Neha Narkhede and Jun Rao, "Kafka: a Distributed Messaging System for Log Processing"** (NetDB 2011). Kafka's original design, short and still accurate in its core ideas.
- **Hector Garcia-Molina and Kenneth Salem, "Sagas"** (SIGMOD 1987). The original idea behind long transactions made of compensatable steps.
- **Pat Helland, "Life beyond Distributed Transactions: an Apostate's Opinion"** (2007). Why large systems give up distributed transactions, and what they do instead.
- **Gregor Hohpe and Bobby Woolf, *Enterprise Integration Patterns*** (2003). The vocabulary of messaging: channels, routers, dead letters, idempotent receivers. Old examples, timeless patterns.
- **Tyler Akidau et al., "The Dataflow Model"** (VLDB 2015). Event time, windows, watermarks and triggers; the concepts behind every modern stream processor.

## Reliability and operations

- **Michael Nygard, *Release It!*** (2nd edition, 2018). Stability patterns (timeouts, circuit breakers, bulkheads) and the production failures that motivated them.
- **Jeffrey Dean and Luiz André Barroso, "The Tail at Scale"** (Communications of the ACM, 2013). Why fan-out makes rare slowness common, and hedged requests as a fix.
- **Nathan Bronson et al., "Metastable Failures in Distributed Systems"** (HotOS 2021). How retries and caches can keep a system down after the trigger is gone.
- **Alex Hidalgo, *Implementing Service Level Objectives*** (O'Reilly, 2020). A whole book on choosing SLIs and SLOs that people actually use.
- **Charity Majors, Liz Fong-Jones and George Miranda, *Observability Engineering*** (O'Reilly, 2022). Debugging production with high-cardinality events and traces rather than dashboards alone.
- **Benjamin Sigelman et al., "Dapper, a Large-Scale Distributed Systems Tracing Infrastructure"** (Google, 2010). The paper behind distributed tracing and OpenTelemetry's model.
- **Brendan Burns et al., "Borg, Omega, and Kubernetes"** (ACM Queue, 2016). Lessons from three generations of Google's cluster managers, and why Kubernetes looks the way it does.
- **Public postmortems**: Cloudflare, GitHub, Google Cloud and AWS publish detailed incident reports. Read them like case studies: trigger, propagation, detection, recovery.

## Performance

- **Brendan Gregg, *Systems Performance*** (2nd edition, 2020). Methodologies (USE, workload characterization), operating system internals and tools; the reference for finding where time goes.
- **Simon Eskildsen, "napkin-math"** (GitHub). Measured numbers and practice problems for back-of-the-envelope estimates; pairs with [latency numbers](info:latency-numbers).
- **Brian Goetz et al., *Java Concurrency in Practice*** (2006). Still the clearest account of the Java memory model, safe publication and thread-safe design, even though virtual threads came later.
- **Neil Gunther, *Guerrilla Capacity Planning*** (2007). Queueing and the Universal Scalability Law, for predicting where throughput stops growing.
- **JMH samples** (in the OpenJDK JMH repository). Worked examples of every way a Java micro-benchmark can lie, and how JMH prevents it.

## Security

- **Adam Shostack, *Threat Modeling: Designing for Security*** (2014). The practical method behind [threat modeling](info:threat-modeling), including STRIDE.
- **Google, *Building Secure and Reliable Systems*** (2020), free at sre.google. Security and reliability as one discipline: least privilege, recovery, design for understandability.
- **OWASP Top 10 and the OWASP Cheat Sheet Series** (owasp.org). Concise, current guidance on injection, SSRF, session management and more.
- **OAuth 2.0 Security Best Current Practice** (IETF RFC 9700). What the OAuth specifications learned from a decade of attacks; read it before designing an integration.
- **Ruoming Pang et al., "Zanzibar: Google's Consistent, Global Authorization System"** (USENIX ATC 2019). Relationship-based access control at scale, and the inspiration for several open-source permission systems.

## Search and AI systems

- **Christopher Manning, Prabhakar Raghavan and Hinrich Schütze, *Introduction to Information Retrieval*** (2008, free online). Inverted indexes, ranking and evaluation from first principles.
- **Stephen Robertson and Hugo Zaragoza, "The Probabilistic Relevance Framework: BM25 and Beyond"** (2009). Where BM25 comes from and what its parameters mean.
- **Yury Malkov and Dmitry Yashunin, "Efficient and robust approximate nearest neighbor search using Hierarchical Navigable Small World graphs"** (2016/2018). The HNSW paper behind most vector indexes.
- **Gordon Cormack, Charles Clarke and Stefan Büttcher, "Reciprocal Rank Fusion outperforms Condorcet and individual Rank Learning Methods"** (SIGIR 2009). The two-page paper behind the simplest good way to merge rankings.
- **Patrick Lewis et al., "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks"** (NeurIPS 2020). The paper that named RAG.
- **Anthropic, "Building effective agents"** (December 2024). A clear distinction between workflows and agents, with patterns, from people who build both.
- **Simon Willison's writing on prompt injection**, including "The lethal trifecta" (2025). The clearest ongoing explanation of why prompt injection is a systems problem.
- **[aiengineering.info](https://balaji1202.github.io/aiengineering.info/)**. The sibling tutorial: model APIs, RAG, agents, evals and running agents in production, from the application side.

## System design

- **Alex Xu, *System Design Interview*** (volume 1, 2020; volume 2 with Sahn Lam, 2022). Worked designs in the interview format, useful for practice after this tutorial's [classic designs](info:url-shortener).
- **The System Design Primer** (GitHub, Donne Martin). A free, broad collection of topics and exercises; good for review.
- **Butler Lampson, "Hints for Computer System Design"** (1983). Forty-year-old advice on interfaces, performance and fault tolerance that still applies almost unchanged.
- **Jerome Saltzer, David Reed and David Clark, "End-to-End Arguments in System Design"** (1984). Why correctness checks belong at the ends of a system; the reasoning behind idempotency keys and application-level acknowledgments.

## Keep going

For how to keep learning after this tutorial (practice, reading groups, building in public), see [keep learning](info:keep-learning).

## Summary

- Start with *Designing Data-Intensive Applications*, the Google SRE books and *Database Internals*.
- Read the Raft paper with the visualization, and two or three Jepsen analyses in full.
- For each area, one book and one or two papers go a long way: *Systems Performance* for performance, *Release It!* and "The Tail at Scale" for reliability, Shostack and RFC 9700 for security.
- Public postmortems are free case studies; read them regularly.
- For the AI side, follow the links into aiengineering.info, the RAG and HNSW papers, and current writing on prompt injection.
