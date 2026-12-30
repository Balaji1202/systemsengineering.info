**Cloudflare (global rollout of expensive work):**
- Can configuration and rule changes be rolled out to a small fraction of servers first, with automatic rollback?
- Is there an upper bound on the CPU time or memory a single request can consume, and is it enforced?

**GitLab (wrong server, untested backups):**
- When did we last restore a backup into a fresh environment, and how long did it take?
- Which destructive commands could an operator run against the wrong environment, and what stops them?

**S3 (blast radius, slow cold start):**
- What is the largest amount of capacity one command or one person can remove at once, and is there a floor?
- How long does a full restart of this system from zero take, and when did we last measure it?

**GitHub (automatic failover, split brain):**
- What happens if the network between sites fails for 30 seconds and then recovers: which side accepts writes, and how are diverged writes reconciled?
- Does failover require proof that the old primary has stopped (fencing), or only that it's unreachable?

**Knight Capital (reused flags, inconsistent deploys):**
- How do we verify that every instance runs the same version after a deploy, and what alerts if one doesn't?
- Is there a policy that flags and fields are never reused for a new meaning, and a process that removes old flags?
