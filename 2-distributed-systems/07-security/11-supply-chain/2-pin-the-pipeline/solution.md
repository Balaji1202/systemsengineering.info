Problems:

- **`pull_request_target` plus checking out the pull request's code.** `pull_request_target` runs in the context of the base repository, with its secrets and a write token, and this workflow then builds the *contributor's* code. Anyone who opens a pull request from a fork can change the `pom.xml` (or a test) to print `DEPLOY_TOKEN`. Use `pull_request` for untrusted code.
- **`permissions: write-all`**: the job's token can push code, create releases and change settings. It needs to read the repository.
- **Mutable references**: `@v4` is a tag and `@main` a branch; whoever controls those repositories controls your build. Pin to full commit SHAs (keep the tag in a comment so updates stay readable). A third-party action that runs `mvn` setup also deserves a look at whether you need it at all.
- **A deploy secret in the build job**: building doesn't need it. Deploy in a separate job that runs only on the main branch, with its own environment and approval.
- **No dependency verification**: add `--strict-checksums` so a tampered artifact fails the build.

```yaml
name: build
on:
  push:
    branches: [main]
  pull_request:
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@<full-commit-sha>   # v4.x.y
      - uses: actions/setup-java@<full-commit-sha> # v4.x.y
        with:
          distribution: temurin
          java-version: '25'
      - run: mvn -B --strict-checksums package
```

Look up each SHA from the action's release page and let Dependabot or Renovate propose updates to them. Deployment goes in its own workflow or job, triggered from `main`, as in [build once, promote](info:build-once-promote).
