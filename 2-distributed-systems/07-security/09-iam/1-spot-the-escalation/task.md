importance: 4

---

# Spot the escalation

The CI pipeline's role has this policy, which a reviewer approved because "it can't touch data":

```json
{
  "Version": "2012-10-17",
  "Statement": [
    { "Effect": "Allow", "Action": ["ecr:*"], "Resource": "*" },
    { "Effect": "Allow", "Action": ["ecs:UpdateService", "ecs:RegisterTaskDefinition"], "Resource": "*" },
    { "Effect": "Allow", "Action": "iam:PassRole", "Resource": "*" }
  ]
}
```

How could someone who controls a CI job read the production database? What would you change?
