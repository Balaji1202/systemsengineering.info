importance: 4

---

# Block secrets before they're committed

Add a git `pre-commit` hook that runs gitleaks on the **staged** changes and refuses the commit if it finds a secret. Use the `ghcr.io/gitleaks/gitleaks:v8.30.0` image so nobody has to install anything. Test it by staging a file containing a fake key.

Then explain why a pre-commit hook isn't enough on its own, and what you'd add.
