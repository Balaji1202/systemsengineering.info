A version with the six parts (symptom, method, evidence, cause, fix, before and after), with placeholders in brackets:

> **Symptom.** `POST /checkout` p99 was [480 ms] at [120 requests per second] in production, against a goal of 300 ms.
>
> **Method.** Reproduced with an open-loop load test at [120 requests per second] for [5 minutes] against a staging database with a production-sized tax table, [3 runs]; traces of the slowest 1% of requests.
>
> **Evidence.** In traces, the `loadTaxRules` span took [310 ms] of the p99 request and ran [one query per cart line]. CPU on the service was [25%].
>
> **Cause.** Tax rules were loaded from the database for every line of every cart, although they change [once a day].
>
> **Fix.** Load the rules once into an in-process cache with a [10-minute] expiry; added a test that checkout runs at most [3] queries.
>
> **Result.** p99 [480 → 140 ms], p50 [90 → 35 ms], database queries per checkout [12 → 2]; spread between runs [±8%]. Same responses for [500 recorded carts]. Rules can be up to [10 minutes] stale after a change, which tax owners accepted.

To fill in the placeholders you need: the goal, the load model and data, the repeat runs and their spread, the trace or profile that shows the cause, an equivalence check, and the cost of the change (here, staleness).
