importance: 5

---

# Prove the fast version gives the same answer

Every optimization in the article changes how `Search.handle` computes its response, but none of them may change *what* it returns.

Write a small program that calls `Search.handle(query, fixes)` with no fixes and with all four fixes, for many queries, and reports every query where the two responses differ. Choose queries that exercise the edge cases: no matches, an empty query, different case, non-ASCII characters, and numbers that match many product names.

Then break the `sortkey` fix on purpose: precompute the key as `p.priceCents() + "-" + p.id()` instead of calling `sortKey(p)`. It looks equivalent. Does your program catch it?
