importance: 4

---

# What the no-op changes

The Figure 8 test turns off the no-op that a new leader appends in its own term. Suppose it's on, and the rule is still removed (`COMMIT_OLD_TERMS`). Walk through steps (c) and (d) again. Can S5 still win term 5 and overwrite `A`? What does this tell you about why random chaos runs, which use the no-op, hardly ever hit the Figure 8 bug?
