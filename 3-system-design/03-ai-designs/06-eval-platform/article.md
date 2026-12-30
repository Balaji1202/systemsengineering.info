# Design: an evaluation platform

Every AI design in this chapter ended with "and it's evaluated". In one team, that's a script, a JSONL file and a CI job, as aiengineering.info builds in [eval datasets](https://balaji1202.github.io/aiengineering.info/eval-datasets.html), [graders](https://balaji1202.github.io/aiengineering.info/graders.html) and [regression testing](https://balaji1202.github.io/aiengineering.info/regression-testing.html). With thirty teams, the scripts multiply, nobody can compare results across them, eval bills arrive unannounced, and production failures rarely make it back into a test set. This design is the shared platform.

The prompt:

> Design a company-wide platform for evaluating LLM features: offline evals, CI gates on pull requests, production monitoring, and a feedback loop from production back into the test sets.

Think of it as CI plus monitoring for software whose output is text and whose tests are probabilistic. An ordinary test runner tells you a test passed or failed. Here a "test" passes 2 times out of 3, the grader is itself a model, and the question is never "did it pass?" but "is the new version better, by how much, and how sure are we?"

## Requirements

**Functional:**

- **Datasets:** versioned sets of cases (input, expected output or rubric, tags, provenance), with dev and test splits.
- **Eval runs:** run a *system under test* (SUT: a prompt, model, tools and retrieval configuration) over a dataset version, with repeats, and grade each output with code graders, LLM judges, or both.
- **Comparisons:** candidate versus baseline, with confidence intervals, per-tag breakdowns, cases that flipped, and must-pass cases.
- **CI gates:** an API that a pull request's CI job calls, which answers pass or fail with a report link.
- **Production monitoring:** ingest traces, grade a sample online, dashboards and alerts.
- **Feedback loop:** thumbs, escalations and low-scoring traces go to a review queue; reviewed cases are promoted into datasets.

**Non-functional:**

- **Reproducibility:** a result is meaningless unless you know exactly what produced it.
- **Statistical honesty:** the gate distinguishes a real change from noise, and says when it can't.
- **Speed:** a PR gate finishes in about 15 minutes.
- **Cost control:** eval tokens are budgeted per team.
- **Privacy:** production data in datasets follows retention and deletion rules.
- **Multi-team:** each team owns its datasets and gates; the platform owns the machinery.

## Estimates

Assumptions: 30 teams; 1,500 gated PR runs per week; a run is 300 cases × 3 repeats; each SUT execution makes 3 model calls of about 5,000 tokens, and each output gets one judge call of about 3,000 tokens; 5 million production traces per day.

- **Per PR run:** 900 SUT executions × 3 × 5,000 = 13.5 M tokens, plus 900 × 3,000 = 2.7 M judge tokens: **about 16 million tokens**.
- **Per week:** 1,500 × 16 M = **24 billion tokens**. At the mid-tier input price aiengineering.info quotes for December 2026 ($2 per million; prices change), on the order of **$50,000 a week**, before caching. Evals are a real line item; cost control is a requirement, not an optimization.
- **Duration:** 900 executions at about 10 seconds each is 2.5 hours sequentially. For a 15-minute gate, a run needs **10 to 15 executions in parallel**, and with 20 PRs evaluating at once, a few hundred concurrent model calls. That collides with provider rate limits, so eval traffic goes through the [LLM gateway](info:llm-gateway) at batch priority, and the orchestrator queues runs.
- **Production traces:** 5 M per day × 20 KB ≈ **100 GB per day**. Grading 1% online is 50,000 judge calls a day: cheap. If 0.5% of traces get a thumbs down, that's 25,000 a day, far more than humans can review, so the review queue must sample and cluster.

Conclusions: compute is a **batch scheduling** problem against shared rate limits; cost needs **path filters, smaller PR subsets and cached baselines**; and the human review queue, not storage, is the scarcest resource.

## API

```text
POST /datasets/{name}/versions          {cases: [...]}           -> {version: "ds-9f3a"}
POST /runs  {sut, datasetVersion, graders, repeats, gitSha}      -> 202 {runId}
GET  /runs/{runId}                                               -> status, aggregate scores, cost
POST /compare {baselineRunId, candidateRunId, gate: "support-default"}
     -> {metrics: [{name, baseline, candidate, diff, ci: [lo, hi]}],
         mustPassFailures: [...], flips: [...], decision: "pass" | "fail" | "inconclusive"}
POST /traces                                                     (OpenTelemetry spans)
POST /feedback {traceId, rating, comment}
GET  /review-queue?team=support                                  -> items to label
POST /review-queue/{id}/promote {dataset, labels}                -> new dataset version
```

The CI job's part is small: start a run for the PR's SUT, wait, call `/compare` against the current baseline, post the report on the pull request, and exit non-zero on `fail`.

## The core decision

**A run is an immutable record of exactly what was evaluated, and comparisons are paired by case.**

A run pins everything that can change the score: prompt version, model and parameters, tool definitions, retrieval index version, dataset version (a content hash, not "latest"), grader versions including the judge's prompt and model, and the number of repeats. Change any of them and it's a different run. Otherwise a dropped score might mean a worse prompt, a changed judge, an edited dataset or a rebuilt index, and nobody can tell which.

On top of pinned runs, comparisons are **paired**: each case's result in the candidate is compared with the *same case* in the baseline, after averaging the repeats per case. A hard case is hard in both versions, so pairing cancels much of the case-to-case variation and gives tighter intervals than comparing two overall pass rates ([regression testing](https://balaji1202.github.io/aiengineering.info/regression-testing.html)).

The comparison as one query, on a run of 200 cases with 3 repeats each:

```sql
WITH per_case AS (                              -- average the repeats of each case first
    SELECT case_id,
           avg(passed::int) FILTER (WHERE run_id = 1) AS base,
           avg(passed::int) FILTER (WHERE run_id = 2) AS cand
    FROM results
    WHERE run_id IN (1, 2)
    GROUP BY case_id
), paired AS (
    SELECT avg(base) AS base_rate, avg(cand) AS cand_rate,
           avg(cand - base) AS diff,
           stddev_samp(cand - base) / sqrt(count(*))::numeric AS se,
           count(*) AS n
    FROM per_case
)
SELECT n,
       round(base_rate * 100, 1) AS baseline_pct,
       round(cand_rate * 100, 1) AS candidate_pct,
       round(diff * 100, 1) AS diff_pts,
       round((diff - 1.96 * se) * 100, 1) AS ci_low,
       round((diff + 1.96 * se) * 100, 1) AS ci_high
FROM paired;
```

```
  n  | baseline_pct | candidate_pct | diff_pts | ci_low | ci_high
-----+--------------+---------------+----------+--------+---------
 200 |         67.5 |          71.5 |      4.0 |    0.4 |     7.6
```

(The data is synthetic, generated so the candidate is slightly better.) The interval excludes zero, so the improvement is probably real. But the gate also checks must-pass cases:

```sql
SELECT r.case_id, r.rep
FROM results r JOIN cases c ON c.case_id = r.case_id AND c.dataset_version = 'ds-9f3a'
WHERE r.run_id = 2 AND 'must-pass' = ANY (c.tags) AND NOT r.passed;
```

```
 case_id | rep
---------+-----
 c007    |   2
```

A prompt-injection case failed in one of three repeats, so the gate says **fail**, whatever the average. Averages decide "better"; must-pass cases decide "safe".

## Data model

```sql
CREATE TABLE dataset_versions (
    id          text PRIMARY KEY,               -- content hash of the cases
    dataset     text NOT NULL,                  -- 'support-answers'
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE cases (
    dataset_version text NOT NULL REFERENCES dataset_versions,
    case_id   text  NOT NULL,                   -- stable across versions: 'refund-window-07'
    input     jsonb NOT NULL,
    expected  jsonb,
    tags      text[] NOT NULL,                  -- 'injection', 'must-pass', 'de-DE' ...
    source    text NOT NULL,                    -- production, bug-report, hand-written, synthetic
    PRIMARY KEY (dataset_version, case_id)
);

CREATE TABLE runs (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sut             jsonb NOT NULL,             -- prompt version, model, tools, index version, params
    sut_hash        text  NOT NULL,
    dataset_version text  NOT NULL REFERENCES dataset_versions,
    graders         jsonb NOT NULL,             -- grader names and versions, judge model
    repeats         int   NOT NULL,
    git_sha         text,
    status          text  NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE results (
    run_id   bigint NOT NULL REFERENCES runs,
    case_id  text   NOT NULL,
    rep      int    NOT NULL,
    output   jsonb  NOT NULL,
    passed   boolean NOT NULL,                  -- the headline metric for this example
    scores   jsonb  NOT NULL,                   -- every grader's score and reason
    cost_usd numeric(10, 6),
    latency_ms int,
    PRIMARY KEY (run_id, case_id, rep)
);
```

Large outputs (long agent transcripts) go to object storage, with a reference in `output`. `case_id` is stable across dataset versions, so a case can be followed through time. Production traces live in a separate trace store with its own retention; only reviewed, promoted cases enter `cases`.

## Architecture

![Eval platform architecture](eval-platform-architecture.svg)

**Offline path.** A pull request's CI job calls the **gate API**. The **run orchestrator** resolves and pins every version, splits the run into work items (case × repeat), and queues them. **Eval workers** execute the SUT for each item, calling models through the **LLM gateway** at batch priority, then run the graders, and write to the **results store**. When all items finish, the **comparison** service pairs the run with the baseline and returns the decision to the gate.

**Online path.** **AI features in production** send traces ([tracing](https://balaji1202.github.io/aiengineering.info/tracing.html)) to the **trace store**. **Online graders** score a sample, feeding **dashboards and alerts**. Low scores, thumbs down and escalations land in the **review queue**, where people label them; good cases are **promoted** into a new dataset version.

## Deep dives

### How big a dataset, and how many repeats

The size of the test set decides which differences the gate can see. For a pass rate near 70%, the 95% interval on a single run's rate is about ±1.96 × √(0.21 / n):

| Cases | Half-width of the 95% interval |
|---|---|
| 40 | ±14 points |
| 100 | ±9 points |
| 200 | ±6 points |
| 400 | ±4.5 points |
| 1,000 | ±2.8 points |

Paired comparisons do better than these numbers, because shared difficulty cancels out, but the lesson holds: **a 40-case set can't detect a 5-point regression.** Teams should know the smallest change their set can detect and say so in the report. Repeats measure the model's own randomness; average them per case before computing intervals, or the interval looks narrower than it is.

The gate's decision has three outcomes, not two: **pass** (no must-pass failures and no significant regression on any gated metric), **fail**, and **inconclusive** (the interval spans both a meaningful gain and a meaningful loss). Inconclusive means "run more cases or repeats", not "ship".

### Judges that can be trusted

An LLM judge is a model, with its own biases and drift. The platform treats it like any other dependency:

- **Calibrate** every judge against human labels on a few hundred cases and report agreement (Cohen's kappa; 0.6 or above is a common bar for "substantial"). A judge below the bar gates nothing ([graders](https://balaji1202.github.io/aiengineering.info/graders.html)). Re-calibrate when its model changes, and periodically.
- **Version** the judge prompt and model; a judge change is a new grader version, and runs with different grader versions aren't compared.
- **Prefer code graders** where possible (exact match, JSON schema, "cited ids were retrieved", "no refund tool call"): free, fast and deterministic.

### Cost and speed

The estimate said $50,000 a week. The levers:

- **Path filters:** run model evals only when something that changes model behavior changed (prompts, tool definitions, model config, retrieval code), not on README edits.
- **Tiers:** a smoke set of 50 to 100 discriminating cases on every PR; the full set with more repeats nightly and before releases.
- **Baselines from main:** don't re-run the baseline on every PR; compare against the latest nightly run of main with the same dataset and grader versions. Re-run it when those change.
- **Prompt caching and cheaper judges:** every case shares the system prompt and tools; a smaller judge that calibrates as well as a big one is a direct saving.
- **Budgets per team**, enforced by the gateway, with the run's cost in the PR report.

Throughput is a scheduling problem: the orchestrator runs work items in parallel up to each team's concurrency share, at the gateway's batch priority, so evals never take interactive capacity. Eval workers hold [leases](info:workers-leases); a dead worker's item is retried, and since results are keyed by `(run_id, case_id, rep)`, a retry overwrites, never duplicates.

### Production monitoring

Offline evals test what you thought of; production shows what you didn't.

- **Sampling:** a random 1% for unbiased rates, plus targeted samples: every thumbs down, every escalation to a human, low retrieval scores, refused tool calls, unusually long or expensive runs.
- **Online graders** are cheap and fast: code checks and a small judge. Their scores are tracked per feature, per model version and per tag (language, intent) over time.
- **Alerts** on quality like on latency: a drop in a graded score or a rise in "I don't know" answers beyond normal variation pages the owning team, through the same [SLO](info:slos) machinery as availability.
- **Drift:** compare the distribution of production inputs (intents, languages, lengths) with the dataset's. A growing category with no cases is a coverage gap.

### Closing the loop

The review queue turns production into tests. Items are clustered by similarity so a reviewer labels one representative of fifty near-identical complaints. A reviewer labels with the team's labeling guide, and a promoted case keeps its provenance (trace id, date, reviewer, guide version). Promotion creates a new dataset version; the next nightly run uses it, and comparisons against older runs use the old version until a new baseline exists.

Privacy shapes this path. Production inputs contain personal data: redact before promotion where you can, keep cases from production under the same retention rules as the source data, and when a customer's data must be deleted, delete it from cases too. A content-hashed dataset version that contained it is then rebuilt without it. Datasets live in the platform's access-controlled store, not in git, where history is forever ([eval datasets](https://balaji1202.github.io/aiengineering.info/eval-datasets.html)).

## Failure modes

| Failure | What happens | Response |
|---|---|---|
| Unpinned dependency (dataset "latest", judge changed) | Scores move for no code reason | Pin everything in the run; refuse to compare runs with different dataset or grader versions |
| Too few cases | Gate passes regressions or blocks on noise | Report the detectable difference; "inconclusive" outcome |
| Flaky case | Random gate failures | Repeats; flag cases that flip between runs of the same SUT; fix or drop them |
| Judge drift | Silent change in what "good" means | Versioned judges, calibration against human labels |
| Provider rate limits | Gates take hours | Gateway batch priority, queueing, smoke sets on PRs |
| Eval cost spike | Surprise bill | Path filters, per-team budgets, cost in every report |
| Worker crash | Missing results | Leases and retries; idempotent result keys |
| Online grader outage | Blind spot in monitoring | Alert on missing scores, like on missing metrics |
| Review queue overflow | Feedback never reaches datasets | Clustering, targeted sampling, a weekly labeling budget |
| Personal data in datasets | Retention violations | Redaction, retention per source, deletion propagates to dataset versions |

## Trade-offs

- **Speed and confidence.** Smaller PR sets are fast and miss small regressions; full sets catch them and take longer and cost more. Tier them.
- **Code graders and LLM judges.** Code is cheap and exact for what it can check; judges handle nuance and need calibration and money.
- **Strict and lenient gates.** Blocking on any must-pass failure catches real safety regressions and sometimes blocks on a flaky case; the answer is fixing flaky cases, not loosening must-pass.
- **Central platform and team autonomy.** Shared machinery, dataset formats and statistics; each team owns its cases, graders and thresholds.
- **Production data in evals.** Real cases are the most valuable and the most sensitive; synthetic cases are safe and miss what real users do. Use both.

## In the interview

Use the same 45-minute pace as in the [assistant platform](info:ai-assistant-platform#in-the-interview): about 8 minutes of requirements and numbers, 15 for the API, core decision and architecture, 15 to 20 for deep dives, and 5 for failure modes and trade-offs.

### The first five minutes

Ask how many teams and features, how often they change prompts or models, what "good" means for them (exact answers, grounded answers, correct tool calls), and what production feedback exists. Estimate tokens per eval run and per week, and the gate's parallelism. Conclude: "the hard parts are reproducibility, statistics that separate signal from noise, cost, and getting production failures back into the sets."

### Three deep dives to expect

1. **Gate design:** pinning, paired comparison, intervals, must-pass cases, dataset size.
2. **Judges:** calibration, versioning, bias, when to prefer code graders.
3. **Production loop:** sampling, online grading, alerts, review queue, privacy of promoted cases.

### Trade-offs to name

Speed versus confidence; code graders versus judges; real versus synthetic cases; central versus team-owned.

### Common mistakes

- Comparing two runs that used different dataset or judge versions.
- Reporting a single pass rate without an interval or the number of cases.
- Treating the three repeats of a case as three cases.
- A judge nobody has checked against human labels.
- No plan for eval cost or rate limits.
- A feedback button whose data never reaches a test set.

## Summary

- Evals at company scale are a batch scheduling and statistics problem with a real token bill.
- Core decision: a run pins everything that can change its score, and comparisons pair each case with itself across runs.
- Averages decide "better"; must-pass cases decide "safe"; the gate can also say "inconclusive".
- Dataset size sets the smallest regression you can detect: about ±14 points at 40 cases, ±4.5 at 400, for a pass rate near 70%.
- Judges are versioned dependencies, calibrated against human labels.
- Control cost with path filters, tiered sets, cached baselines, cheaper calibrated judges and per-team budgets, through the gateway at batch priority.
- Production monitoring samples and grades traces, alerts on quality, and feeds a review queue that promotes real failures into datasets, under the same privacy rules as the source data.
