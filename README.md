# systemsengineering.info

A free, open-source tutorial for developers who want to become **backend and systems engineers**: people who understand how servers, databases and distributed systems really work, run them in production, and design them.

It's written for developers who know **Java**, or are learning it with [java.info](https://balaji1202.github.io/java.info/). All examples are in Java. Topics that java.info already teaches, such as Spring Boot, JPA and Docker basics, are linked rather than repeated, and the LLM-specific parts of AI systems are left to [aiengineering.info](https://balaji1202.github.io/aiengineering.info/).

It's organized like a textbook, in four parts:

1. **Backend foundations**: SQL, how servers work (processes, DNS, TCP, TLS, HTTP, threads), database internals, caching, queues and reliability. Ends with a production service you design, build, containerize, observe and load-test.
2. **Distributed systems in production**: data systems, replication and partitioning, consistency and consensus (with a Raft key-value store), events and streaming, real-time delivery, containers and operations, security, cloud infrastructure, search infrastructure and performance.
3. **System design**: a method for design conversations, estimation, design documents, twelve classic designs and six AI system designs, each with an interview-length version.
4. **Reference**: numbers to know, a glossary and further reading.

Every article is short, builds on the previous ones, and has runnable examples. Most end with tasks that have solutions.

The structure is modeled on [javascript.info](https://javascript.info) ([source](https://github.com/javascript-tutorial/en.javascript.info)) and its siblings [java.info](https://github.com/Balaji1202/java.info) and [aiengineering.info](https://github.com/Balaji1202/aiengineering.info).

## What you need

- Java 25 or later.
- Docker, for PostgreSQL, Redis and Kafka.
- A Linux machine or VM helps for the operating-system articles; macOS works for most of them.

## Repository layout

```
1-backend-foundations/          Part 1
  index.md                      part title and introduction
  04-database-internals/        a section
    index.md                    section title
    03-query-plans/             an article; its slug is "query-plans"
      article.md                the article
      1-find-the-missing-index/ a task
        task.md
        solution.md
2-distributed-systems/          Part 2
3-system-design/                Part 3
4-reference/                    Part 4: articles directly in the folder
tools/                          site builder
```

The numbers in folder names set the order. The part after the number is the article's **slug**, used in links: `[Query plans](info:query-plans)`.

## Previewing locally

You need Python 3.10+.

```bash
pip install -r tools/requirements.txt
python3 tools/build.py
python3 -m http.server -d build
```

Then open http://localhost:8000. The build fails if two articles share a slug or an `info:` link points to an article that doesn't exist.

## Publishing

The site is built and deployed to GitHub Pages by `.github/workflows/deploy.yml` on every push to `main`. Pull requests run the same build as a check.

## Contributing

Fixes and new articles are very welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md) first: it explains the file format and the writing style.

## License

See [LICENSE.md](LICENSE.md).
