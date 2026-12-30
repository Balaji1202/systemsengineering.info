importance: 4

---

# Defuse the regex

The article's rule `.*.*=.*;` asks a simple question: "does the text contain an `=` followed later, on the same line, by a `;`?". Yet it takes cubic time on inputs that almost match.

Write a pattern that answers the same question in linear time, check that it agrees with the original on a few sample inputs (including ones with a newline), and time it on inputs up to a million characters.
