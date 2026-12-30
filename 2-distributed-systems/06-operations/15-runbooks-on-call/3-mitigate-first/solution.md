In order:

1. **Declare and communicate (1 minute).** Post in the incident channel: "SEV2, orders failing at 6% since 14:05, investigating, next update 14:20." 6 percent errors on order placement is a burn rate of 60 on a 99.9 percent SLO.
2. **Pick the most likely recent change and reverse it.** The timeouts point at the payments call, and the payments fraud check changed at 14:00, closer to 14:05 than the deploy. Ask the payments on-call to turn their fraud check off (it's presumably behind a flag). That's one change, quick and reversible.
3. **Watch for 3 to 5 minutes.** If the error ratio drops, impact is mitigated.
4. **If not, roll back the orders deploy** (`kubectl rollout undo`): it's the other recent change, and rolling back is cheap even if it turns out to be innocent. Again one change, then watch.
5. **Update the channel** with what you did and what you saw.

What *not* to do first: read the new fraud-check code, raise timeouts, and restart pods all at once. That spends user-visible minutes on diagnosis, and changing three things leaves you unable to say which helped.

Afterwards:

- Why did the fraud check make payments slower, and was the timeout on the orders side appropriate (too long, so requests piled up; or too short)?
- Why did a slow dependency turn into *errors* for orders? Could orders have degraded gracefully, for example by accepting the order and scoring it asynchronously?
- Why didn't the payments team's change show up as a risk to orders? Do their rollouts watch their callers' error rates?
- Did the alert fire promptly, and was the runbook useful?
