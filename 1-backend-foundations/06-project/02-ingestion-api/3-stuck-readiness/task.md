importance: 3

---

# A readiness probe that hangs

Under heavy load all 10 pooled connections are busy. Kubernetes calls `/readyz` with a 1-second timeout. Read `ready()` and `Db.pool()` carefully: what does the probe see, and what does the platform do about it? Is that the behavior you want?
