Problems:

1. **Two builds.** Production runs an image that was never tested. Anything that changed between the two builds (a moved base image tag, a newly resolved dependency, a different tool version) ships untested.
2. **Configuration baked into the image.** The production image contains production settings, possibly credentials, so anyone who can pull it can read them ([Container images](info:container-images): layers never forget). It also means the image can't be promoted: it only works in one environment.
3. **Movable tags.** `orders:staging` and `orders:production` are overwritten on every deploy. There's no record of what ran yesterday, and rolling back means rebuilding an old commit, which may not even produce the same image.
4. **No gate.** Production deploys as soon as staging deploys, without any check that staging actually works.

The fixed pipeline:

- One `build` job builds the image once, tags it with the commit SHA, pushes it, and outputs its **digest**.
- The Dockerfile copies no environment configuration. Settings come from environment variables or mounted files, provided by each environment's deployment.
- `deploy-staging` deploys that digest, then runs smoke tests (including `/version` returns the expected SHA).
- `deploy-production` needs the smoke tests to pass (and, if the team wants, a manual approval), then deploys **the same digest**.
- Rolling back is deploying the previous digest from the deployment history: no rebuild.
