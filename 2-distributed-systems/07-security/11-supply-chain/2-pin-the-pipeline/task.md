importance: 3

---

# Review a pipeline

Review this GitHub Actions workflow for supply chain risks and rewrite it:

```yaml
name: build
on: [push, pull_request_target]
permissions: write-all
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          ref: ${{ github.event.pull_request.head.sha }}
      - uses: some-org/setup-maven@main
      - run: mvn -B package
        env:
          DEPLOY_TOKEN: ${{ secrets.DEPLOY_TOKEN }}
```
