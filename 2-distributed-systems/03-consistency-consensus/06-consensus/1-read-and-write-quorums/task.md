importance: 4

---

# Read and write quorums

Dynamo-style stores don't use majorities for everything. A write goes to `w` replicas and a read asks `r` replicas, out of `n`. A read is guaranteed to see the latest acknowledged write only if every possible read set overlaps every possible write set.

Write `alwaysOverlap(n, w, r)` by brute force, as in the article, and print the table for `n = 5`. What simple rule does the table follow? Which combination would you pick for a read-heavy workload, and what does it cost?
