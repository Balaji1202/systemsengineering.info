importance: 4

---

# A tagging scheme

Your team tags production images like this:

```bash
docker build -t registry.example.com/orders:latest .
docker push registry.example.com/orders:latest
```

and the deployment always runs `registry.example.com/orders:latest`.

1. Describe two concrete problems this causes: one during a rollback and one during an incident review.
2. Propose a scheme: what each build is tagged with, and what the deployment refers to.
