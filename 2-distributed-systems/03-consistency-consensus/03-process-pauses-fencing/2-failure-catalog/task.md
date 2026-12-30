importance: 4

---

# Write a failure catalog

Pick a service you know: the one from [the project part](info:capstone-rfc), or one at work. For each component and each interaction between components, ask: what if it fails, is slow, or happens twice? Write at least ten rows with these columns:

| Component or interaction | Failure | How we detect it | Effect | Mitigation | Residual risk |
|---|---|---|---|---|---|

Then mark each row as **handled automatically**, **escalated to a human**, **undetected**, or **accepted** (a documented decision to live with it), and pick the three most dangerous undetected rows.
