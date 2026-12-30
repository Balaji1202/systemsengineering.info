importance: 4

---

# Asymmetric partitions

Add a fifth kind of fault to the chaos loop in `Chaos.run`: an **asymmetric partition**, where node `a` stops receiving messages from node `b`, but `b` still receives from `a`. Use `net.block(from, to)`.

Run 1,000 seeds of correct Raft, and 300 seeds with the election restriction removed, to check that the harness still catches bugs. Then think: what does a leader experience when it can send to a follower but never hears back from it, and how does Raft cope?
