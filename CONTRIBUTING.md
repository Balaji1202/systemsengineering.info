# Contributing

Thanks for helping. Every improvement, however small, makes the tutorial better for the next reader.

## Ways to help

- **Fix mistakes**: typos, wrong output, outdated API usage. Tools and versions change, so "this no longer works" reports are especially valuable.
- **Improve explanations**: if something confused you, it will confuse others.
- **Add tasks**: exercises with solutions are the most valuable part of each article.
- **Write new articles**: open an issue first describing the topic and where it fits, so we can agree on scope.

## Workflow

1. Fork the repository and create a branch.
2. Make your change.
3. Run `python3 tools/build.py` and check your page in the preview (see the README). The build must pass.
4. Run any code you added or changed. Every example should compile, and should run and print what the article shows.
5. Open a pull request with a short description of what you changed and why.

## File format

### Parts and sections

Each part (top-level folder) and each section has an `index.md` whose first line is its title:

```markdown
# Database internals
```

A part's `index.md` may also have a short introduction paragraph after the title.

### Articles

An article is a folder named `NN-slug` containing `article.md`. The number sets the order within the section; the slug must be unique across the whole tutorial.

`article.md` starts with the title as a level-1 heading. Use `##` and `###` for headings inside the article.

### Tasks

A task is a folder inside the article folder, named `N-task-name`, with two files.

`task.md` starts with metadata, a `---` line, then the task:

```markdown
importance: 5

---

# Find the missing index

A query on the orders table...
```

`importance` goes from 1 to 5 and says how much the task matters for understanding the article.

`solution.md` contains the solution, without a title.

### Links between articles

Link to another article by its slug, with the `info:` prefix:

```markdown
See [query plans](info:query-plans) and [its summary](info:query-plans#summary).
```

Don't link with file paths or `.html` names: `info:` links keep working when articles move.

The sibling tutorials are linked with full URLs. Topics that [java.info](https://balaji1202.github.io/java.info/) or [aiengineering.info](https://balaji1202.github.io/aiengineering.info/) already teach are linked, not taught again:

```markdown
If JDBC is new to you, read [JDBC](https://balaji1202.github.io/java.info/jdbc.html) first.
```

### Code

Use fenced code blocks with a language: `java`, `sql`, `bash`, `yaml`, `json`, `text`. Show output in a block without a language, or in a comment after the line:

```java
System.out.println(rows.size());   // 3
```

### Callouts

For a side note or a warning, use a `smart` or `warn` block, with an optional header:

````markdown
```smart header="MySQL"
MySQL's InnoDB stores rows in the primary-key index itself, so the trade-offs differ.
```

```warn
Never put a password in source code.
```
````

## Writing style

The tutorial is written for **developers who can program in Java and build a simple REST service that uses a database**. They don't yet know what a write-ahead log, a fencing token or a consumer group is. Don't appeal to the reader's background ("as a frontend developer", "you've used React"): build on an earlier article, link it, or assume only what any programmer knows.

- **One idea at a time.** Introduce a concept, show a small example, then explain it. Don't use a concept before the article that introduces it; if you must, link forward to it.
- **Short sentences, plain words.** Prefer "use" to "utilize".
- **Examples over prose.** A ten-line example usually beats a paragraph. Make examples realistic: orders, payments, jobs, users, not `foo` and `bar`.
- **Show the output, and measure.** Show what a command printed. Timings and throughput vary by machine: say what you ran on and call them typical.
- **Explain why, not only how.** Say what problem a technique solves, and what it costs, before showing it.
- **Point out traps.** Common mistakes deserve a `warn` callout.
- **Evidence, not folklore.** Prefer measured claims. When something depends on the workload, say so and show how to measure it.
- **End with a summary.** A `## Summary` section with a few bullet points closes each article.
- **Neutral and timeless.** Avoid "recently", "new" and "currently" unless tied to a date or version. Pin versions of tools and images (`postgres:18`) so examples keep working.
- **American English spelling**, sentence-case headings, and the Oxford comma.

## Code style for examples

- Java 25 or later. Small examples are single files run with `java Example.java`; projects use Maven (see [Maven](https://balaji1202.github.io/java.info/maven.html)).
- The JDK first: `java.net.http`, `com.sun.net.httpserver`, `java.util.concurrent`, virtual threads. Add a library only when the article is about what it does (JDBC driver, HikariCP, Jedis, Kafka clients, Jackson, Caffeine, JMH).
- PostgreSQL 18, Redis 8 and Kafka 4 run in Docker. Pin image versions.
- 4-space indentation. Read passwords and keys from the environment, never from source code.
- Keep examples as short as possible but complete enough to run. When an example is a fragment, the surrounding code should be obvious.

## Code of conduct

Be kind and assume good intent. Review comments are about the text, not the person. Newcomers to backend and systems work are especially welcome as contributors: if something was hard for you to learn, your perspective is exactly what an article needs.
