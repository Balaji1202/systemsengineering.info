deep: true

---

# IAM and least privilege

This is a deep dive: it applies the least-privilege principle from [authentication and authorization](info:authn-authz) to cloud permissions and database roles, by building a small policy evaluator. You can skip it and continue with [secrets management](info:secrets-management).

In a GitHub organization you decide who gets read, write or admin on each repository, and you know the feeling of granting admin "just for now" and never taking it back. Cloud **IAM** (identity and access management) is that problem for every resource your system touches: databases, buckets, queues, secrets, the machines themselves. It's also where many breaches start, because permissions are granted generously and rarely reviewed.

The examples use AWS-style policy syntax, because it's the most widely known; Google Cloud and Azure use different words for the same ideas. We test the *evaluation logic* with a small evaluator, not a real cloud account, so check your provider's documentation and policy simulator before relying on a policy.

## The vocabulary

- **Principal**: who is asking. A user, a role, a service account, a workload.
- **Action**: what they want to do: `s3:GetObject`, `sqs:SendMessage`.
- **Resource**: what it applies to: a bucket, a prefix in it, a queue.
- **Policy**: a document that allows or denies actions on resources, optionally under **conditions** (only with MFA, only from a network, only before a date).
- **Role**: a set of permissions a principal can **assume temporarily**, receiving short-lived credentials.

A policy statement in AWS's JSON looks like this:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject"],
      "Resource": "arn:aws:s3:::order-exports/reports/*"
    }
  ]
}
```

## Three evaluation rules

Most IAM systems decide with the same three rules:

1. **Default deny**: if nothing allows a request, it's denied.
2. **Explicit allow**: a matching allow permits it...
3. **...unless an explicit deny matches.** Deny always wins.

Those rules fit in a few lines of Java. Statements match on actions and resources with `*` wildcards, plus exact-match conditions:

```java
import java.util.List;
import java.util.Map;

public class PolicyEval {
    enum Effect { ALLOW, DENY }

    record Statement(Effect effect, List<String> actions, List<String> resources, Map<String, String> conditions) {
        boolean matches(Request r) {
            return actions.stream().anyMatch(a -> glob(a, r.action()))
                    && resources.stream().anyMatch(p -> glob(p, r.resource()))
                    && conditions.entrySet().stream()
                           .allMatch(c -> c.getValue().equals(r.context().get(c.getKey())));
        }
    }

    record Request(String action, String resource, Map<String, String> context) {}

    // the three rules: explicit deny wins, then explicit allow, otherwise deny
    static String decide(List<Statement> policy, Request r) {
        boolean allowed = false;
        for (Statement s : policy) {
            if (!s.matches(r)) continue;
            if (s.effect() == Effect.DENY) return "DENY (explicit)";
            allowed = true;
        }
        return allowed ? "ALLOW" : "DENY (implicit)";
    }

    static boolean glob(String pattern, String value) {          // "*" matches any run of characters
        String regex = ("\\Q" + pattern + "\\E").replace("*", "\\E.*\\Q");
        return value.matches(regex);
    }

    public static void main(String[] args) {
        var broad = List.of(
                new Statement(Effect.ALLOW, List.of("s3:*"), List.of("*"), Map.of()));
        var narrow = List.of(
                new Statement(Effect.ALLOW, List.of("s3:GetObject", "s3:PutObject"),
                        List.of("arn:aws:s3:::order-exports/reports/*"), Map.of()));
        var guarded = List.of(
                narrow.get(0),
                new Statement(Effect.DENY, List.of("s3:*"),
                        List.of("arn:aws:s3:::order-exports/reports/legal-hold/*"), Map.of()));
        var mfa = List.of(
                new Statement(Effect.ALLOW, List.of("s3:DeleteObject"),
                        List.of("arn:aws:s3:::order-exports/*"), Map.of("mfa", "true")));

        var requests = List.of(
                new Request("s3:GetObject", "arn:aws:s3:::order-exports/reports/x.csv", Map.of()),
                new Request("s3:DeleteObject", "arn:aws:s3:::order-exports/reports/x.csv", Map.of()),
                new Request("s3:GetObject", "arn:aws:s3:::customer-pii/dump.csv", Map.of()),
                new Request("s3:GetObject", "arn:aws:s3:::order-exports/reports/legal-hold/case-9.csv", Map.of()));

        System.out.printf("%-58s %-16s %-16s %s%n", "request", "broad", "narrow", "narrow + deny");
        for (Request r : requests) {
            System.out.printf("%-58s %-16s %-16s %s%n",
                    r.action() + " " + r.resource().replace("arn:aws:s3:::", ""),
                    decide(broad, r), decide(narrow, r), decide(guarded, r));
        }
        var del = "arn:aws:s3:::order-exports/reports/x.csv";
        System.out.println("delete without MFA: " + decide(mfa, new Request("s3:DeleteObject", del, Map.of())));
        System.out.println("delete with MFA:    " + decide(mfa, new Request("s3:DeleteObject", del, Map.of("mfa", "true"))));
    }
}
```

```
request                                                    broad            narrow           narrow + deny
s3:GetObject order-exports/reports/x.csv                   ALLOW            ALLOW            ALLOW
s3:DeleteObject order-exports/reports/x.csv                ALLOW            DENY (implicit)  DENY (implicit)
s3:GetObject customer-pii/dump.csv                         ALLOW            DENY (implicit)  DENY (implicit)
s3:GetObject order-exports/reports/legal-hold/case-9.csv   ALLOW            ALLOW            DENY (explicit)
delete without MFA: DENY (implicit)
delete with MFA:    ALLOW
```

The **broad** policy (`s3:*` on `*`) lets the export job read customer PII and delete anything: a bug or a stolen credential has unlimited reach. The **narrow** policy allows exactly what the job needs and denies everything else *implicitly*. The **explicit deny** on the legal-hold prefix overrides any allow, including a broad one someone adds by mistake next year. That's how guardrails are built: protected data gets an explicit deny that no ordinary policy can undo.

## Least privilege in practice

1. **Start from nothing** and add what the workload actually uses. "Start broad and tighten later" doesn't happen.
2. **Name actions and resources specifically.** A `*` in either is the main smell in any policy review.
3. **Use roles with short-lived credentials**, not long-lived access keys. Workloads get temporary credentials from the platform: instance profiles on VMs, workload identity in Kubernetes.
4. **One identity per service and per environment**, so one compromise doesn't grant the others' access, and logs show who did what.
5. **Separate duties**: the role that deploys isn't the role that reads production data.
6. **Add conditions** for sensitive actions: MFA, source network, time.
7. **Review and prune.** Cloud providers can report permissions unused for, say, 90 days; remove them.
8. **Break-glass access**: an audited, time-limited emergency role instead of standing admin rights.

## Privilege escalation hides in "harmless" permissions

Some permissions grant permissions. A role that may attach policies to itself, create access keys for other users, or pass a more powerful role to a new machine (AWS's `iam:PassRole`) is effectively an admin. Review these the way you'd review `*`. Cross-account trust policies should name the specific principal they trust, not a whole account.

Keep policies in version control as infrastructure as code ([Terraform](info:terraform)), so every change is reviewed, and alert on sensitive actions: role assumptions, policy changes, reads of secrets.

## The same idea in Postgres

Your database has IAM too: roles and grants. The jobs API needs to insert and read jobs; the worker needs to read jobs and update their status. Neither needs to delete or drop anything. Give them separate roles. Run this as `postgres` in the `security` database from [authentication and authorization](info:authn-authz) (`docker exec -it se-postgres psql -U postgres -d security`):

```sql
CREATE TABLE jobs (id bigserial PRIMARY KEY, tenant text NOT NULL, payload jsonb, status text DEFAULT 'queued');
CREATE ROLE jobs_api LOGIN;
CREATE ROLE jobs_worker LOGIN;
GRANT SELECT, INSERT ON jobs TO jobs_api;
GRANT USAGE ON SEQUENCE jobs_id_seq TO jobs_api;
GRANT SELECT, UPDATE (status) ON jobs TO jobs_worker;      -- one column only
```

Now try to misbehave as each:

```sql
SET ROLE jobs_api;
INSERT INTO jobs (tenant, payload) VALUES ('acme', '{"kind":"report"}');
DELETE FROM jobs;
DROP TABLE jobs;
RESET ROLE;
SET ROLE jobs_worker;
UPDATE jobs SET status = 'done' WHERE id = 1;
UPDATE jobs SET tenant = 'other' WHERE id = 1;
CREATE TABLE stash (x text);
RESET ROLE;
```

```
INSERT 0 1
ERROR:  permission denied for table jobs
ERROR:  must be owner of table jobs
UPDATE 1
ERROR:  permission denied for table jobs
ERROR:  permission denied for schema public
```

The API can't delete or drop; the worker can change `status` and nothing else; neither can create tables. (Since PostgreSQL 15, ordinary roles can't create objects in the `public` schema unless granted.) If an [SQL injection](info:injection-ssrf) bug slips into the worker, the attacker inherits exactly this much. Real deployments give each role a password from a secrets manager or, better, short-lived credentials; [secrets management](info:secrets-management) covers rotation.

## Summary

- IAM decides which principal may perform which action on which resource, under which conditions.
- Default deny, explicit allow, and explicit deny wins. Explicit denies make guardrails that later allows can't undo.
- Least privilege: start from nothing, name actions and resources, prefer short-lived role credentials, one identity per service and environment, and prune unused permissions.
- Permissions that grant permissions (`iam:PassRole`, attaching policies) are privilege-escalation paths; review them like `*`.
- Databases have IAM too: separate roles for API and worker, with column-level grants where it helps.
