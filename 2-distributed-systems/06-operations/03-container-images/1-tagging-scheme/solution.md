**Rollback.** To roll back you need the *previous* image, but `latest` now points at the broken one, and the old digest has no name you can find quickly. Worse, if a machine restarts a container mid-rollback, it may pull whatever `latest` means at that moment.

**Incident review.** "What was running at 14:05?" has no answer. Two servers that pulled `latest` an hour apart may have run different code under the same name, and logs that record the image name record only `latest`.

A scheme that fixes both:

- Tag every build with the **git commit SHA** (for example `orders:3f9a1c2`). It's unique, immutable in practice, and links straight to the code.
- Optionally add a human-friendly release tag (`orders:1.14.0`) that points at the same digest.
- Have deployments refer to the SHA tag, or better, to the **digest** the CI build reported (`orders@sha256:...`), so that what runs is byte-for-byte what was tested.
- Expose the commit SHA inside the running service (a `/version` endpoint, a label on metrics and logs), so "what is running" is one request away.

Rolling back is then "deploy the previous SHA", which is always in the deployment history.
