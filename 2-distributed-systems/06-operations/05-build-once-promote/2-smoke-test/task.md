importance: 3

---

# Write the smoke test

After each deploy, the pipeline should check that the right version is actually serving. Write `SmokeTest.java`: given a base URL and an expected commit SHA, it calls `/version` (as in the article's `OrdersApi`), and exits with status 0 if the service answers within 2 seconds with that version, or 1 otherwise, printing why. Retry for up to 30 seconds, because a fresh deploy may need a moment to start.

Use only the JDK (`java.net.http.HttpClient`). Run it against the container from the article.
