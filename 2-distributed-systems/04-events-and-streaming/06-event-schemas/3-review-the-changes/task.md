importance: 3

---

# Review three changes

For a topic with `BACKWARD_TRANSITIVE` compatibility, decide whether the registry accepts each change, and what an old consumer and a replay from the beginning would see:

1. Add an optional field `gift_message` with default `""`.
2. Change `total` from a decimal number of euros to an integer number of cents, keeping the name.
3. Add a new value `KIOSK` to the `channel` enum.
