A data generator (Postgres, with a fixed seed so you get the same numbers on a rerun):

```sql
SELECT setseed(0.42);
INSERT INTO dataset_versions (id, dataset) VALUES ('ds-9f3a', 'support-answers');
INSERT INTO cases (dataset_version, case_id, input, tags, source)
SELECT 'ds-9f3a', 'c' || lpad(g::text, 3, '0'), '{}',
       CASE WHEN g <= 10 THEN '{injection,must-pass}'::text[] ELSE '{policy}'::text[] END, 'production'
FROM generate_series(1, 200) g;
INSERT INTO runs (sut, sut_hash, dataset_version, graders, repeats, status) VALUES
  ('{"prompt": "v41", "model": "mid-tier-2026-10"}', 'a1', 'ds-9f3a', '{"judge": "faithfulness@v3"}', 3, 'done'),
  ('{"prompt": "v42", "model": "mid-tier-2026-10"}', 'b2', 'ds-9f3a', '{"judge": "faithfulness@v3"}', 3, 'done');
-- each case has its own difficulty; the candidate is a little better on average
WITH difficulty AS (SELECT case_id, random() AS d FROM cases)
INSERT INTO results (run_id, case_id, rep, output, passed, scores)
SELECT r.id, d.case_id, rep, '{}',
       CASE WHEN d.case_id = 'c007' AND r.id = 2 AND rep = 2 THEN false
            WHEN d.case_id <= 'c010' THEN true
            ELSE random() < LEAST(1, 1.5 * (1 - d.d) + CASE WHEN r.id = 2 THEN 0.08 ELSE 0 END) END,
       '{}'
FROM difficulty d, runs r, generate_series(1, 3) rep;
```

The comparison query is the one in the article. On this data it reports a 4.0-point improvement with an interval of 0.4 to 7.6. The two half-widths:

```sql
WITH per_case AS (
    SELECT case_id,
           avg(passed::int) FILTER (WHERE run_id = 1) AS base,
           avg(passed::int) FILTER (WHERE run_id = 2) AS cand
    FROM results WHERE run_id IN (1, 2) GROUP BY case_id
)
SELECT round(100 * 1.96 * stddev_samp(cand - base) / sqrt(count(*))::numeric, 1) AS paired_half_width,
       round(100 * 1.96 * sqrt((var_samp(base) + var_samp(cand)) / count(*)), 1) AS unpaired_half_width,
       round(corr(base, cand)::numeric, 2) AS correlation
FROM per_case;
```

```
 paired_half_width | unpaired_half_width | correlation
-------------------+---------------------+-------------
               3.6 |                 7.2 |        0.76
```

Your numbers will differ slightly if you change the seed or generator.

Each case's results in the two runs are strongly correlated (0.76): a hard case is hard for both versions. The variance of a difference is var(base) + var(cand) − 2·cov(base, cand), so a large positive covariance shrinks it. Pairing removes the case-to-case difficulty and leaves the change itself. The unpaired interval (±7.2) would include zero for this 4-point improvement; the paired one (±3.6) doesn't. Same data, same cost, twice the resolution. That's why the platform stores results by `case_id` and always compares case by case.
