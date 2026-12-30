The path: register a new task definition whose task role is the *production application's* role (or any more powerful role in the account), which `iam:PassRole` on `*` allows; point it at an image they pushed (`ecr:*`); and update the service to run it (`ecs:UpdateService`). Their code now runs with the production role, which can read the database credentials and the database. The CI role never touched data directly; it didn't need to.

Changes:

- Restrict `iam:PassRole` to the one role the deployed service should use (`"Resource": "arn:aws:iam::<account>:role/jobs-api-task"`), and add a condition that it may only be passed to ECS (`"Condition": {"StringEquals": {"iam:PassedToService": "ecs-tasks.amazonaws.com"}}`).
- Scope ECR actions to push and pull on the service's own repository, not `ecr:*` on everything.
- Scope `ecs:UpdateService` to the service's ARN.
- Better still, have CI only build and push, and let a separate deploy step with its own role promote the image ([build once, promote](info:build-once-promote)), so a compromised build can't deploy by itself.

The general lesson: when reviewing a policy, ask not only "what can this do?" but "what can this make something *else* do?"
