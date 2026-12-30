importance: 5

---

# A guard with a useful failure message

Turn the allocation guard from the article into a check that a CI job can run: it exits normally when `CsvExport.toCsv` is within budget, and fails with an exception otherwise. The failure message should tell the person who broke it what was measured, what the budget is, and what to do.

Make it fail on purpose by measuring `toCsvConcat` instead, and read your message as if you'd never seen this code.
