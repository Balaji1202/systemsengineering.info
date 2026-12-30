`.git/hooks/pre-commit` (make it executable with `chmod +x`):

```bash
#!/bin/sh
# block commits whose staged changes contain secrets
exec docker run --rm -v "$(git rev-parse --show-toplevel)":/repo -w /repo \
     ghcr.io/gitleaks/gitleaks:v8.30.0 git --pre-commit --staged --no-banner /repo
```

Stage a fake key and try to commit:

```bash
KEY="sk_live_""51HxQ2vKj8yT6mN3pR7wZ0cB4dF9gL2sA"   # built in two pieces so this page doesn't trip scanners
echo "stripe_key = \"$KEY\"" > app.properties
git add app.properties && git commit -m "add config"
```

```
INF 0 commits scanned.
INF scanned ~57 bytes (57 bytes) in 18.5ms
WRN leaks found: 1
```

The hook exits with status 1, so git aborts the commit and `git log` doesn't show it. (Add `-v` to see the finding itself.)

A hook isn't enough because it lives in each clone's `.git/hooks`, isn't versioned or installed automatically, and anyone can skip it with `git commit --no-verify`. Add the same scan as a **required CI check** on every pull request (scanning the commits in the pull request, not just the final files), turn on your platform's push protection and secret scanning if it has them, and scan the full history once when you adopt the tool. The hook catches mistakes early and cheaply; CI is the control.
