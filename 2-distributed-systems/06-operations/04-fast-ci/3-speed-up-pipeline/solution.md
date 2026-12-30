Changes:

1. **Cache dependencies** (`cache: maven` in `setup-java`). Assume a warm cache restores in about 0.5 min instead of 3.
2. **Cheap checks first:** format and compile in a first job.
3. **Parallel jobs:** unit tests, integration tests and the image build each need only the compiled code or the sources, not each other's results, so they can run side by side after the first job.
4. **Layer cache for the image** (`cache-from/cache-to: type=gha`). Assume a code-only change rebuilds in about 1.5 min.
5. **Push only from `main`**, and only after both test jobs pass. Pull requests still build the image, to prove it builds.

```
check (restore cache 0.5 + format 0.5 + compile 0.5)     1.5 min
then in parallel:
    unit tests                                            0.5 + 2 = 2.5 min
    integration tests                                     0.5 + 6 = 6.5 min
    image build (cached layers)                           1.5 min
then, on main only: push                                  1 min
```

- A formatting mistake now fails after about **1.5 minutes** instead of 16.
- A green pull request finishes in about 1.5 + 6.5 = **8 minutes** (the slowest parallel job decides). On `main`, about 9 minutes with the push.

The remaining bottleneck is the integration suite. If it keeps growing, split it into shards that run in parallel, or check whether all its tests need a real database. Every job also restores its own cache, which is why each parallel branch pays about 0.5 minutes of setup; that's the usual price of parallelism.
