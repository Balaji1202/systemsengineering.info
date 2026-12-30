The observer stores values as `term/command`.

- Some node applied, at index 486, the entry `c1-484` from **term 1**: a write by client 1, created by the leader of term 1. A node only applies committed entries (as far as it knows), so the term-1 leader had counted a majority for it, and client 1 was very likely told "OK".
- Later, some node applied, at the same index, an **empty command from term 3**: the no-op that a new leader appends when it takes over.

So a leader of term 3 was elected whose log **ended before index 486**, missing a committed entry. It appended its no-op at index 486, and since logs flow from leader to followers, its version replaced `c1-484` on the others. With the election restriction, the voters that held `c1-484` would have refused to vote for a candidate with a shorter log of an older last term; without it, any three votes made a leader.

The first violation is the most useful because it's the **cause**. Once replicas have diverged, every later index can differ too, and the remaining 1,836 messages are consequences. Like a compiler's first error.
