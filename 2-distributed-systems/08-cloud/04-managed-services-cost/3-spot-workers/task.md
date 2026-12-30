importance: 3

---

# Workers on spot capacity

The team moves the scheduler's workers to spot instances. On AWS, a spot instance gets a two-minute interruption notice before it's reclaimed; Kubernetes and most orchestrators turn that into a `SIGTERM` to the containers on the node.

1. Walk through what happens to the jobs a worker holds when its instance is reclaimed, with the code from [the project chapter](info:workers-leases). Is anything lost?
2. A few job kinds run for up to 10 minutes. What goes wrong for them, and what would you change?
3. Why should the API and Postgres not run on spot capacity?
