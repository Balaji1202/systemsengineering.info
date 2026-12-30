1. ±1.96 × √(0.7 × 0.3 / 60) ≈ ±1.96 × 0.059 ≈ **±11.6 points**. A paired comparison is narrower, but nowhere near ±3.

2. The gate is working; the dataset can't answer the question. It's honest to say "a 5-point drop on 60 cases is within noise", and wrong to read that as "no regression". The report should state the smallest detectable change, and a result like this should come back as **inconclusive**, not pass.

3. In rough order of value:
   - **More cases.** Interval width shrinks with √n: four times the cases halves it. Roughly 400 to 1,000 cases are needed to get near ±3 to ±4 for a single rate; paired comparisons need fewer. Mine production traces and bug reports for them, through the review queue.
   - **Pair by case** if they don't already, and use **repeats** (averaged per case) to reduce the noise from the model's own randomness.
   - **Make the dangerous cases must-pass.** Regressions that matter most (injection, wrong refunds, leaking data) shouldn't depend on an average at all.
   - **Tier it:** keep a fast smoke set on PRs and run the large set nightly and before releases, so the gate stays quick and regressions are still caught within a day.
