Each list adds `weight / (60 + rank)`, with ranks starting at 1.

**Equal weights:**

| Doc | Keyword | Semantic | Score |
|---|---|---|---|
| A | 1/61 | 1/64 | 0.0320 |
| C | 1/63 | 1/62 | 0.0320 |
| E | | 1/61 | 0.0164 |
| B | 1/62 | | 0.0161 |
| F | | 1/63 | 0.0159 |
| D | 1/64 | | 0.0156 |

Order: A, C, E, B, F, D. A and C are found by both retrievers and score about twice as much as anything else. A edges out C by a tiny margin (0.032018 against 0.032002), so close that a tie-breaker matters.

**Keyword weight 0.5:**

| Doc | Score |
|---|---|
| C | 0.5/63 + 1/62 = 0.0241 |
| A | 0.5/61 + 1/64 = 0.0238 |
| E | 0.0164 |
| F | 0.0159 |
| B | 0.5/62 = 0.0081 |
| D | 0.5/64 = 0.0078 |

Order: C, A, E, F, B, D. C overtakes A because its better rank is in the semantic list, which now counts more. B and D, found only by keyword, drop below F, found only by semantic. Documents found by both lists still lead: lowering a weight changes the order among documents with the same kind of evidence much more than it overturns agreement.
