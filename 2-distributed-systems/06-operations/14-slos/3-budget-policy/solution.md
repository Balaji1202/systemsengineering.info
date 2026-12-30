One possible policy; what matters is that it's specific, agreed in advance, and written down.

**Orders service error-budget policy.** SLO: 99.9 percent of `POST /orders` requests return a non-5xx response at the ingress, over a rolling 30 days. The remaining budget is shown on the team dashboard.

- **Above 50 percent remaining.** Normal operation. Deploy as often as needed. Risky changes (schema migrations, new dependencies) are fine with the usual review.
- **Between 25 and 50 percent.** Each production deploy needs a written rollback step in its pull request. Planning includes at least one reliability item.
- **Below 25 percent.** Risky changes need approval from the tech lead and must use a canary. Half of the team's capacity goes to the top causes of budget burn until the budget is back above 25 percent.
- **Exhausted.** Feature releases stop. Only fixes, reliability work and security patches ship until the rolling window is back above zero. The team writes a short review of what consumed the budget.

**Exceptions** (a legal deadline, a critical customer commitment) are decided by the engineering manager and the product manager together, and recorded with the reason.

**Dependencies.** Budget burned by an outage of a dependency still counts, because users felt it. The review asks what the service could have done (timeouts, fallbacks, a cache, degrading gracefully) and turns the answers into work. If one dependency repeatedly burns the budget, the team escalates with data to that dependency's owners or changes the design to depend on it less.

**Review.** The SLO and this policy are reviewed every quarter. If the budget is never more than 20 percent spent, consider tightening the SLO or shipping faster.
