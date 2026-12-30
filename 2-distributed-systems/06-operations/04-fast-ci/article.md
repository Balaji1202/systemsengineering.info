# CI that stays fast and trusted

A pull request triggers linting, tests and a build, and a red check blocks the merge. When that pipeline takes 40 minutes, people stop waiting for it, batch several changes into one pull request, and start clicking "re-run" without reading the failure.

[Continuous integration with GitHub Actions](https://balaji1202.github.io/java.info/ci.html) set up a working pipeline for a Maven project: build, test, Testcontainers, branch protection and an image push. This article is about keeping that pipeline **useful** as a project and a team grow. A pipeline is a system with two properties that decay if nobody looks after them: how quickly it answers, and whether its answer can be trusted.

## What CI is for

A pipeline exists to give every change, from every person, the same fast and reliable verdict. Four goals follow:

1. **Fast feedback.** The first useful answer should arrive within a few minutes, and the whole run within about ten. Past that, people switch to other work, and a failure is discovered after they've forgotten the change.
2. **A reliable signal.** Red must mean a real problem. A pipeline that's sometimes red for no reason teaches everyone to ignore red.
3. **The same build everywhere.** If it passes in CI and fails on a laptop, or the other way around, the environments differ. Containers for dependencies (Testcontainers or service containers) remove most of those differences.
4. **Least privilege.** The pipeline runs third-party code (actions, Maven plugins, your dependencies' build scripts). It should hold only the permissions each step needs.

Speed matters beyond convenience. Slow feedback makes changes bigger, and bigger changes are harder to review and riskier to deploy. The research behind the DORA metrics, which studies thousands of software teams, found that teams with short **lead time** (commit to production) and frequent deploys also have *lower* change failure rates. The pipeline is the first part of that lead time.

## Order stages from cheap to expensive

Most broken changes are caught by the cheapest checks: the code doesn't compile, the formatting is off, a unit test fails. Run those first so that a broken change fails in one minute instead of ten:

1. **Format and compile:** seconds to a minute.
2. **Static checks:** a linter, a dependency vulnerability check.
3. **Unit tests:** a minute or two.
4. **Integration tests** against real Postgres or Redis: a few minutes.
5. **Build the image**, and push it only from `main`.
6. Later, deploy to a test environment and run end-to-end checks ([Build once, promote everywhere](info:build-once-promote)).

Steps that don't depend on each other should run **in parallel**. Unit and integration tests need the same compiled code, but neither needs the other's result:

![The pipeline: a quick check job, then unit and integration tests in parallel, then the image job](fast-ci-pipeline.svg)

The times in the picture are an example. Measure your own: GitHub shows each job's and step's duration, and the slowest step is where to start.

## A workflow built for speed and safety

Here's a GitHub Actions workflow for a Maven service that follows those rules. The integration tests are the `*IT` classes, run by a Maven profile named `integration` that uses the Failsafe plugin and skips the unit tests.

```yaml
name: ci

on:
  push:
    branches: [main]
  pull_request:

permissions:
  contents: read

concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: ${{ github.ref != 'refs/heads/main' }}

jobs:
  check:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@v5
      - uses: actions/setup-java@v5
        with: { distribution: temurin, java-version: "25", cache: maven }
      - run: ./mvnw -B -q spotless:check compile

  unit:
    needs: check
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v5
      - uses: actions/setup-java@v5
        with: { distribution: temurin, java-version: "25", cache: maven }
      - run: ./mvnw -B test

  integration:
    needs: check
    runs-on: ubuntu-latest
    timeout-minutes: 20
    steps:
      - uses: actions/checkout@v5
      - uses: actions/setup-java@v5
        with: { distribution: temurin, java-version: "25", cache: maven }
      - run: ./mvnw -B verify -Pintegration

  image:
    needs: [unit, integration]
    runs-on: ubuntu-latest
    timeout-minutes: 15
    permissions:
      contents: read
      packages: write
    steps:
      - uses: actions/checkout@v5
      - uses: docker/setup-buildx-action@v3
      - uses: docker/login-action@v3
        if: github.ref == 'refs/heads/main'
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}
      - uses: docker/build-push-action@v6
        with:
          context: .
          push: ${{ github.ref == 'refs/heads/main' }}
          tags: ghcr.io/${{ github.repository }}:${{ github.sha }}
          cache-from: type=gha
          cache-to: type=gha,mode=max
```

What each piece is for:

- **`permissions: contents: read`** at the top gives every job a read-only token by default. Only the `image` job asks for `packages: write`, the right to push to GitHub's registry. If a compromised action runs in the test jobs, it can't push anything.
- **`concurrency`** cancels an older run of the same branch when you push again. Nobody needs the verdict on a commit that has already been replaced. On `main` the runs aren't cancelled, so every merged commit gets its image.
- **`check`** fails fast on formatting and compile errors. Spotless is one formatter plugin; use whatever your project has.
- **`unit` and `integration`** both wait for `check`, then run at the same time. The total time is the longer of the two, not the sum.
- **`cache: maven`** restores the local Maven repository between runs, so dependencies aren't downloaded every time.
- **`timeout-minutes`** stops a hung test from holding a runner for the default six hours.
- **The image** is built on every run, which proves the Dockerfile still works, but pushed only from `main`. The layer cache (`type=gha`) stores Docker layers in GitHub's cache, so unchanged layers ([Container images](info:container-images)) aren't rebuilt.
- **The tag is the commit SHA**: unique, immutable in practice, and traceable to the exact code.

The workflow wasn't run on GitHub for this article, but it passes `actionlint`, a linter for workflow files. Check yours with it before you push.

```smart header="Testcontainers or service containers?"
GitHub Actions can start databases for a job with a `services:` block, much like a Compose file. Testcontainers does the same from inside the tests. Prefer Testcontainers for Java projects: the tests start the exact database they need, the same way on a laptop and in CI, and each test class can get a fresh one. Service containers are handy when the tests aren't written in Java, or when the database must be configured in ways the tests don't control.
```

## Pin what you run

The `@v5` in `actions/checkout@v5` is a tag in someone else's repository, and tags can move ([Container images](info:container-images) made the same point about image tags). An attacker who takes over an action's repository can point its tag at malicious code that then runs with your pipeline's token. Security-sensitive teams pin third-party actions to a full commit SHA and let a bot such as Dependabot propose updates:

```yaml
- uses: docker/build-push-action@<full 40-character commit sha>  # v6
```

[Supply chain security](info:supply-chain) covers this, and the same question for your Maven dependencies.

## Flaky tests are production bugs

A **flaky test** passes and fails on the same code. Its cost isn't the wasted rerun; it's that every false red teaches the team that red might not mean anything, and then a real failure gets rerun until it happens to pass.

The numbers are worse than intuition suggests. If each of 300 tests fails spuriously in 0.5 percent of runs, the chance that a whole run is green is 0.995^300, about 22 percent. Most runs would be red for no reason.

The most common cause in backend tests is **timing**: a test that waits a fixed time for asynchronous work and hopes it's done. Here's a stand-in for such a test, run 500 times. `placeOrder` confirms the order on a background thread, usually within 20 ms, occasionally slower:

```java
import java.time.Duration;
import java.util.concurrent.ThreadLocalRandom;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.Supplier;

public class FlakyDemo {
    // The code under test: confirms an order on a background thread, usually within 20 ms.
    static AtomicReference<String> placeOrder() {
        var status = new AtomicReference<>("PENDING");
        Thread.startVirtualThread(() -> {
            var random = ThreadLocalRandom.current();
            int ms = random.nextInt(10, 20);
            if (random.nextInt(100) < 3) ms += 40;    // now and then the machine is busy
            sleep(ms);
            status.set("CONFIRMED");
        });
        return status;
    }

    // Flaky: guesses how long the work takes.
    static boolean testWithSleep() {
        var status = placeOrder();
        sleep(30);
        return status.get().equals("CONFIRMED");
    }

    // Stable: waits for the condition, with a generous deadline.
    static boolean testWithPolling() {
        var status = placeOrder();
        return waitUntil(() -> status.get().equals("CONFIRMED"), Duration.ofSeconds(2));
    }

    static boolean waitUntil(Supplier<Boolean> condition, Duration timeout) {
        long deadline = System.nanoTime() + timeout.toNanos();
        while (System.nanoTime() < deadline) {
            if (condition.get()) return true;
            sleep(5);
        }
        return false;
    }

    static void sleep(long ms) {
        try { Thread.sleep(ms); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
    }

    public static void main(String[] args) {
        int runs = 500, sleepFailures = 0, pollFailures = 0;
        for (int i = 0; i < runs; i++) {
            if (!testWithSleep()) sleepFailures++;
            if (!testWithPolling()) pollFailures++;
        }
        System.out.printf("sleep(30):  %d of %d runs failed%n", sleepFailures, runs);
        System.out.printf("polling:    %d of %d runs failed%n", pollFailures, runs);
    }
}
```

A typical run:

```
sleep(30):  16 of 500 runs failed
polling:    0 of 500 runs failed
```

The sleeping test is right 97 percent of the time, which is exactly what makes it dangerous: it passes on the author's laptop, then fails on a busy CI runner. The polling version waits for the *condition*, with a deadline far above normal, so it's as fast as the code allows and fails only when something is really wrong. In JUnit tests, the Awaitility library provides the same idea with a readable API.

Other common causes:

- **Shared state between tests**: two tests use the same database rows, so the result depends on the order they run in. Give each test its own data (unique IDs) or its own schema.
- **Wall-clock time**: a test that breaks at midnight, at month end, or in another time zone. Inject a `java.time.Clock` and use a fixed one in tests.
- **Fixed ports**: two test JVMs both try to listen on 8080. Bind to port 0 and ask which port you got.
- **Real network calls** to services outside the test's control.

Treat flakiness like an outage, with a process:

1. **Detect.** A test that failed and then passed on rerun, with no code change, is flaky by definition. Record it.
2. **Quarantine.** Move it out of the blocking suite (a JUnit tag the pipeline excludes) and open a ticket with an owner. Don't leave it blocking everyone while it's investigated.
3. **Fix or delete.** A quarantined test that nobody fixes within a fixed time is deleted. It wasn't protecting anything.

```warn header="Automatic retries hide real bugs"
Configuring the build to rerun failed tests until they pass makes the pipeline green and the signal worthless. Some "flaky" tests are flaky because the *code* has a race condition, which will fail in production the same way. Rerun to *detect* flakiness, never to hide it.
```

## Keeping it fast as it grows

When the pipeline gets slow, measure first, then use the usual tools:

- **Cache** dependencies and Docker layers, as above.
- **Parallelize** independent jobs, and split a long test suite across several runners (a matrix of shards).
- **Run only what changed** in large repositories: path filters (`on: pull_request: paths: [...]`) or build tools that know the dependency graph.
- **Move slow suites off the merge path.** End-to-end tests that take 30 minutes can run after merge or on a schedule, as long as someone looks at their results.
- **Delete tests that never fail and test nothing new.** Coverage of the same path five times costs minutes on every run.

## Summary

- CI exists to give every change a fast, trustworthy verdict. Aim for a first answer in minutes and a full run in about ten.
- Order stages from cheap to expensive, run independent jobs in parallel, cache dependencies and layers, and cancel runs for superseded commits.
- Start with read-only permissions and grant more only to the job that needs it. Pin third-party actions, ideally to a commit SHA.
- Flaky tests destroy the signal: 300 tests at 0.5 percent flakiness give a green run only about one time in five.
- Most flakiness is timing, shared state, clocks or ports. Wait for conditions instead of sleeping, isolate data, and inject the clock.
- Detect, quarantine with an owner, then fix or delete. Never paper over flakiness with automatic retries.
