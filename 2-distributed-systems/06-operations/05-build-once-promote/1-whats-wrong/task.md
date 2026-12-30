importance: 5

---

# What's wrong with this pipeline?

A team deploys like this:

```yaml
deploy-staging:
  steps:
    - run: docker build --build-arg ENV=staging -t orders:staging .
    - run: docker push orders:staging
    - run: ./deploy.sh staging orders:staging

deploy-production:
  needs: deploy-staging
  steps:
    - run: docker build --build-arg ENV=production -t orders:production .
    - run: docker push orders:production
    - run: ./deploy.sh production orders:production
```

The Dockerfile uses `ENV` to copy `config/staging.properties` or `config/production.properties` into the image. List the problems, and describe the fixed pipeline.
