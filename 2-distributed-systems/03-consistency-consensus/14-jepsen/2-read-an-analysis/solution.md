There's no single answer, since it depends on the analysis you chose. A strong summary has this shape:

- **Setup:** "System X version V, five nodes, default replication settings plus the recommended 'strict' read mode; faults: process kills, network partitions, process pauses, clock skew."
- **Claim:** quote the documentation's exact words ("linearizable single-key operations", "serializable transactions") and note any conditions the docs attach.
- **Findings,** each with its fault and its explanation:
  - "Lost acknowledged writes after leader failover with the default write setting": acknowledged before a majority stored it, the majority-commit rule from [consensus](info:consensus) and [Raft](info:raft).
  - "Stale reads from a node that had been partitioned away": a deposed leader serving local reads, the read path from [consistency models](info:consistency-models).
  - "Anomalies only when clocks were skewed": correctness depending on wall-clock time, see [clocks](info:clocks).
  - "Duplicate effects after client timeouts": unknown outcomes retried without deduplication, see [unreliable networks](info:unreliable-networks).
- **Vendor response:** which issues were fixed and in which version, which were documented instead, and which defaults changed.
- **What you'd ask before using it:** the configuration that is actually safe, and whether your workload's operations are covered by the guarantee.

If you can't map a finding to a concept from this chapter, that's a sign to reread the analysis's explanation section: Jepsen reports usually walk through the exact sequence of events behind each anomaly.
