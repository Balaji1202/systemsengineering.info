# Threat modeling

A user opens the jobs app, sees that the "delete" button is hidden for them, and sends the delete request with `curl` anyway. If the server only trusted the app to hide the button, the job is gone. **Anything that reaches the client can be read and changed by the user**, which is why the client is never the place where a rule is enforced.

Security starts from that attitude and applies it to the whole system: assume that every boundary will be probed, and design so that one mistake doesn't become a disaster. This chapter covers identity (who is calling), trust between machines, secrets, the code you didn't write, and running code you don't trust. It starts with the habit that ties them together: **threat modeling**, asking "what can go wrong, and what will we do about it?" before the system is built.

## Security is a design property

Most serious security flaws aren't clever exploits of buggy code. They're **missing decisions**. Nobody decided who may see an invoice, so everyone who is logged in can. Nobody decided what the job workers may reach, so they can reach everything. Those flaws are cheapest to fix on a whiteboard, which is why a security chapter starts with a design exercise instead of a tool.

A few principles show up in every article that follows:

1. **Assume breach.** Some credential will leak, some dependency will be vulnerable, someone will click the wrong link. Design so that one failure has a small **blast radius**.
2. **Least privilege.** Every person, service and token gets only the access it needs, for only as long as it needs it.
3. **Defense in depth.** Don't rely on one control. Network, identity, application and data layers each assume the others may fail.
4. **Secure by default.** The safe behavior is what happens when nobody configures anything: new endpoints are closed, new sandboxes have no network.
5. **Make the secure path the easy path.** If the safe way is painful, people route around it.
6. **Keep it simple.** Every feature you don't need is attack surface you don't need.
7. **Verify on every request.** Check identity and permission at the point of use, not once at the edge. This is the idea behind the phrase "zero trust".

## The four questions

Adam Shostack's framing of threat modeling is four questions:

1. **What are we building?** Draw it.
2. **What can go wrong?** Walk a checklist of threat types.
3. **What are we going to do about it?** Choose a response for each threat.
4. **Did we do a good job?** Review it, and test the mitigations.

We'll answer them for the jobs service from [the project part](info:capstone-rfc): an HTTP API that accepts jobs, a Postgres database, and workers that run the jobs, some of which call third-party APIs.

## Step 1: draw a data-flow diagram

A data-flow diagram has five kinds of things:

- **External actors**: users, admins, partners, and the attacker.
- **Processes**: your API, your workers.
- **Data stores**: databases, buckets, queues.
- **Data flows**: arrows between them.
- **Trust boundaries**: dashed lines where the level of trust changes. The internet and your load balancer. Your service and a third party. One tenant's data and another's.

![Data-flow diagram of the jobs service with trust boundaries](threat-modeling-data-flow.svg)

Drawing it already found something: the admin connects to Postgres directly with `psql`, across the internet boundary. That arrow deserves a question of its own.

Threats concentrate **where data crosses a trust boundary**, because that's where unchecked input arrives and where privileges change. Look hardest at the arrows that cross a dashed line.

## Step 2: STRIDE

**STRIDE** is a checklist of six threat types. Each one breaks a security property:

| Threat | Breaks | Question to ask | Example in the jobs service |
|---|---|---|---|
| **S**poofing | Authentication | Can someone pretend to be another user or service? | A forged token submits jobs as another tenant |
| **T**ampering | Integrity | Can data be changed in transit or at rest? | A job's payload is edited in the database, or in transit without TLS |
| **R**epudiation | Accountability | Can someone deny doing something because there's no record? | An admin deletes jobs and nothing records who did it |
| **I**nformation disclosure | Confidentiality | Can data leak? | `GET /jobs/{id}` returns another customer's job; secrets in logs |
| **D**enial of service | Availability | Can the system be made unavailable? | A flood of `POST /jobs`, a 2 GB body, an expensive query |
| **E**levation of privilege | Authorization | Can someone do what they shouldn't? | A read-only token writes; a job handler escapes its sandbox |

Walk STRIDE over **every element and every flow** in the diagram, not just the ones that look interesting. For the API process, ask all six questions. For the arrow from the workers to the partner API, ask all six again. It's mechanical, and that's the point: the mechanical walk finds the boring threats that cause most breaches.

## Step 3: record and rank

Put every threat in a table with a rough **likelihood** and **impact**. Low, medium and high are enough; precision here is fake.

| # | Element | Threat | Likelihood | Impact | Response |
|---|---|---|---|---|---|
| 1 | `GET /jobs/{id}` | Disclosure: any logged-in user reads any job | High | High | Ownership check in the query, plus a test |
| 2 | `POST /jobs` | DoS: unbounded bodies and request rates | High | Medium | Body size limit, [rate limit](info:rate-limiting) per key |
| 3 | Worker handlers | Elevation: user-supplied logic runs with the worker's credentials | Medium | High | Sandbox, least-privilege database role, no network |
| 4 | Database password | Disclosure: secret in the repository or logs | Medium | High | Secrets manager, secret scanning, rotation |
| 5 | Admin actions | Repudiation: no audit trail | Medium | Medium | Append-only audit log with actor and time |
| 6 | API to Postgres | Tampering: plaintext connection | Low | High | TLS to the database |
| 7 | Dependencies | Elevation: a compromised library runs in our process | Medium | High | Pin, scan and review updates |

Spend your effort from the top of the impact column down, not on what's fun to fix.

## Step 4: decide and follow through

For each important threat, pick one of four responses:

- **Mitigate** it with a control (the ownership check).
- **Eliminate** it by removing the feature (do admins need `psql` from the internet at all?).
- **Transfer** it to someone better placed (a managed database handles disk encryption).
- **Accept** it, in writing, with a reason and a date to revisit.

Then create tickets, and for every mitigation write the **test that proves it works**. A threat model that produces no tickets and no tests is theater.

```smart header="Where the rest of the chapter fits"
Most rows in that table have an article: spoofing is [authentication](info:authn-authz), [OAuth](info:oauth-pkce) and [token validation](info:jwt-validation); service-to-service spoofing and tampering is [mutual TLS](info:mtls); row 4 is [secrets management](info:secrets-management); row 7 is [supply chain security](info:supply-chain); row 3 is [sandboxing](info:sandboxing). The chapter ends with [an audit of your own system](info:security-audit) that checks them all.
```

## Make it routine

A threat model isn't a document you write once for the whole company:

- **Do it per feature**, in the design review, in about half an hour. A new integration or a new kind of data reopens the model.
- **Include the attacker's view**: "If I wanted to steal this, what would I try first?" Include two attackers people forget: the **insider** (malicious or just mistaken) and the **compromised dependency**.
- **Include tenants**: in a multi-tenant product, "customer A reads or slows down customer B" is its own category. [Tenant isolation](info:tenant-isolation) goes deeper.
- **Keep it next to the code** (`docs/threat-model.md`), so it changes when the code does.

```warn header="Common ways threat models fail"
- Listing only exotic attacks and missing the boring ones: a missing authorization check, a secret in a log line.
- Drawing no trust boundaries, so every arrow looks equally safe.
- Ranking by what's interesting instead of by impact.
- Writing a model that nobody reads and that produces no tickets.
```

## Summary

- Most security flaws are missing design decisions, so look for them at design time.
- Principles: assume breach, least privilege, defense in depth, secure defaults, easy secure paths, simplicity, and verification on every request.
- Draw a data-flow diagram with trust boundaries; threats concentrate where data crosses them.
- Walk **STRIDE** (spoofing, tampering, repudiation, information disclosure, denial of service, elevation of privilege) over every element and flow.
- Rank by likelihood and impact; respond by mitigating, eliminating, transferring or accepting; turn each mitigation into a ticket and a test.
- Repeat per feature, and include the insider, the compromised dependency, and other tenants.
