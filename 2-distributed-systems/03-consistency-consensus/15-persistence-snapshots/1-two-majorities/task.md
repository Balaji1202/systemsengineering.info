importance: 4

---

# Two majorities that don't meet

Write a small program that checks a membership change by brute force. Number the nodes A to E, represent a set of nodes as a bitmask, list every majority of the old configuration and every majority of the new one, and report whether some old majority and some new majority have no node in common.

Check three changes: {A, B, C} to {A, B, C, D, E}, {A, B, C} to {A, B, C, D}, and {A, B, C, D} to {A, B, C, D, E}. Which ones are safe to make in one step, and why does the result match the rule "one server at a time"?
