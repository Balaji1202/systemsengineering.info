importance: 3

---

# Design the promotion path

The bucket module lives in its own repository, tagged `v1.4.0`, and `envs/dev`, `envs/staging` and `envs/prod` all use it. You release `v1.5.0`, which adds server-side encryption with a customer-managed key.

Describe, step by step, how the change reaches production: which files change in which order, what runs in CI at each step, who approves what, and what you check in each plan. What would you do if the staging plan shows something unexpected?
