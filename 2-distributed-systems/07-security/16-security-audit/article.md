# Auditing your own system

A security review is a checklist habit, like a pre-merge review, applied to a whole system. Doing one on **your own** system, as an attacker would, is the fastest way to turn this chapter's ideas into findings you can fix.

This article gives you a method, a checklist that points back to each earlier article, an attack plan for the sandboxed parts, and the shape of a report people will act on. Run it against the jobs service from [the project part](info:ingestion-api), or against any service you own.

## The method

1. **Scope**: what's in? The API, the workers, the database, the deployment manifests, the CI pipeline, the sandbox. Write it down.
2. **Re-read the threat model** from [threat modeling](info:threat-modeling). Each threat becomes something to test or check.
3. **Walk the checklist**, recording a **finding** for each failure: title, where, impact, how to reproduce, the fix, and a severity.
4. **Attack** what the checklist can't settle by reading: the two-user test, token tampering, the sandbox attack suite.
5. **Fix the most important findings**, each with a regression test.
6. **Write the report.**

Record every check as pass, fail or not applicable, **with evidence**: the command you ran and what it printed. "Looked fine" isn't evidence.

## The checklist

**Identity and access**
- Every endpoint requires authentication except the ones meant to be public (health, login). Identity comes from the verified credential, never from the body or a header the client sets ([authentication and authorization](info:authn-authz)).
- Every object access checks ownership or tenant in the query. Test it with two users.
- Admin operations are separate, authorized and audited.
- Token validation pins the algorithm and checks issuer, audience, expiry and scope ([JWT validation](info:jwt-validation)).
- Sessions: cookie attributes, CSRF defenses, server-side logout, timeouts, refresh rotation ([sessions](info:sessions-csrf)).

**Input and output**
- Parameterized SQL everywhere; allow-lists for identifiers ([injection and SSRF](info:injection-ssrf)).
- Body size, rate and concurrency limits ([rate limiting](info:rate-limiting)).
- Schema validation of every JSON body: types, ranges, unknown fields.
- No user-supplied URL is fetched without SSRF protections.
- Error responses don't leak stack traces, SQL or internal host names.

**Data**
- No secrets in the repository (scan the full history), images or logs ([secrets management](info:secrets-management)).
- The database user is least-privilege; the API can't `DROP`; workers have their own role.
- TLS to the database and between services; certificates are monitored for expiry ([mutual TLS](info:mtls)).
- Sensitive fields are redacted in logs; retention is defined.
- Backups exist, are encrypted, and **a restore has been tested**.

**Runtime and deployment**
- Containers run as non-root, with a read-only root filesystem where possible, dropped capabilities and resource limits.
- Network policies: only the API reaches the database; workers and sandboxes have limited egress ([egress control](info:egress-control)).
- Images pinned and scanned; dependency findings triaged ([supply chain security](info:supply-chain)).
- CI: minimal token permissions, actions pinned to SHAs, no secrets for fork builds.
- Deployment credentials are short-lived and scoped.

**Detection and response**
- An audit log for sensitive actions: who, what, when, from where.
- Alerts on spikes in authentication failures, privilege changes, and unusual volumes.
- A written response procedure: who is paged, how to rotate secrets, how to isolate a service ([runbooks and on-call](info:runbooks-on-call)).

**Untrusted code**
- Code you didn't write runs in a sandbox with every limit, no standing secrets, and no network by default ([running code you didn't write](info:sandboxing), [resource limits](info:resource-limits)).

## Techniques that find real bugs quickly

**The two-user test.** Create two users (and two tenants, if you have them). For every endpoint, call it as user A with user B's ids. Then as A with B's token on A's ids. Every unexpected `200` is a finding. The authorization matrix task in [authentication and authorization](info:authn-authz) automates it.

**Token tampering.** Edit a claim and keep the signature; strip the signature; switch `alg` to `none` or `HS256`; replay a token issued for another audience; send an expired one. The seven tokens from [JWT validation](info:jwt-validation) are a ready-made suite.

**Hostile inputs.** Huge bodies, deeply nested JSON, wrong types, negative numbers, very long strings, Unicode edge cases, null bytes. For Java parsers, a coverage-guided fuzzer such as Jazzer runs as a JUnit test and explores inputs you wouldn't think of.

**Read the code as an attacker.** Search for the patterns that cause the bugs in this chapter:

```bash
grep -rnE 'createStatement|executeQuery\("|\+ *" *(WHERE|AND|ORDER BY)' src/      # string-built SQL
grep -rnE 'Runtime\.getRuntime\(\)\.exec|"sh", *"-c"' src/                         # shell commands
grep -rnE 'HttpClient|URI\.create\(.*(param|request|body)' src/                    # server-side fetches
grep -rnE 'ObjectInputStream|enableDefaultTyping|activateDefaultTyping' src/       # unsafe deserialization
grep -rnE 'TrustManager|HostnameVerifier|setWantClientAuth' src/                   # TLS shortcuts
```

Each hit isn't a bug; each is a place to look.

**Run the scanners.** Secrets (gitleaks over the full history), dependencies (OSV or your scanner of choice), the container image, Kubernetes manifests against the Pod Security Standards, and infrastructure code with a policy linter.

**Try to escalate.** Pretend you're a compromised worker, or code in the sandbox. What can you read? What can you reach on the network? What credentials are in your environment? Answer by running commands from inside, not by reading configuration.

## An attack plan for the sandbox

For anything that runs untrusted code, plan the attacks before you start, and record each one, including the ones that were contained:

| # | Attack | Expected control |
|---|---|---|
| 1 | Infinite loop, `sleep` forever, deep recursion | External timeout, stack limit |
| 2 | Fork bomb, many background processes | pids limit |
| 3 | Memory bomb; many small allocations | Memory limit, no swap |
| 4 | Thousands of open files; a huge sparse file | `RLIMIT_NOFILE`, tmpfs size |
| 5 | Flood stdout and stderr | Output cap in the supervisor |
| 6 | Read `/proc`, `/sys`, the environment, other processes | PID namespace, clean environment |
| 7 | `mount`, `mknod`, `chroot`, `ptrace`, `unshare` | Non-root, no capabilities, seccomp |
| 8 | Write outside the scratch area; persist across runs | Read-only root, ephemeral sandboxes |
| 9 | Connect to the internet, the host, `169.254.169.254` | No network, or the egress proxy |
| 10 | DNS lookups, ICMP | No resolver, port 53 blocked |
| 11 | Use an allowed host as a relay for data | Path allow-lists, volume limits |
| 12 | Cancel a run mid-way, crash the supervisor | No leaked sandboxes, files or cgroups |

If the code is written by a model with tools, add the agent-level attacks: prompt injection through tool results and file names, identity arguments the model shouldn't control, and tokens reused across runs. aiengineering.info covers those in [prompt injection](https://balaji1202.github.io/aiengineering.info/prompt-injection.html) and [least privilege for tools](https://balaji1202.github.io/aiengineering.info/least-privilege.html).

Teams doing this for the first time tend to find the same kinds of thing: a limit that was configured but never applied, an identity taken from a request argument, an error message that leaks internals, a timeout in one layer but not the next, sandboxes or files left behind after a cancellation, and logs that can't reconstruct what happened. Look for those first.

## Severity

Use a simple scale, and reason from likelihood and impact:

- **Critical**: remote and unauthenticated, with serious data access or control.
- **High**: an authenticated user can reach others' data or escalate privileges.
- **Medium**: needs unusual conditions, or has limited impact.
- **Low**: hardening.

Be honest about uncertainty, and resist severity inflation: a report where everything is critical trains people to ignore it.

## The report

A useful internal report fits on two pages:

1. **Scope and method**: what you looked at, how, and for how long.
2. **Summary**: findings by severity, and the three that matter most.
3. **Findings table**: id, title, severity, status.
4. **Details of each high or critical finding**: description, impact, reproduction steps with evidence, fix, owner, deadline.
5. **What was verified as good**, so readers know what was covered.
6. **Residual risks accepted**, with reasons.
7. **Recommendations for process**: a threat model per feature, scanners in CI, the attack suite as a regression test, the next review date.

Include the numbers: "34 checks, 28 passed; 12 sandbox attacks, all contained after 2 fixes" is more convincing than "no issues found", and it tells the next reviewer where to start.

## Handling findings responsibly

- **Fix before you announce.** Keep details need-to-know until the fix is out.
- **Test the fix with the same reproduction**, then add it as a **regression test** so it can't quietly return.
- **Make it continuous**: rerun after significant changes, add new attacks from incidents and public research, and consider an external review or bug bounty before a public launch.
- **In someone else's system**, report privately to its owners with enough detail to reproduce, and go no further than a proof of concept.

## Summary

- Audit your own system on purpose: scope it, start from the threat model, walk a checklist with evidence, attack what reading can't settle, fix, report.
- The two-user test, token tampering, hostile inputs, code search for risky patterns, scanners, and trying to escalate from inside find most real bugs.
- Plan sandbox attacks in advance and record contained ones as well as failures.
- Rate severity from likelihood and impact without inflation.
- A two-page report with reproduction steps, what was verified, and accepted risks gets acted on. Every fixed finding becomes a regression test.
