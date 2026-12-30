1. **A cross-tenant leak.** A Larkspur employee asks "what is our refund window?" and gets "30 days", built from Larkspur's documents. A Birchwood customer asks the same question and gets the cached "30 days", although Birchwood's policy is 14 days. Worse, if the answer quoted an internal Larkspur document, Birchwood now has its contents. Prevented by **`tenant_id`** in the key and in the vector search's `WHERE` clause.

2. **A permission leak inside one tenant.** An HR user asks "what are the salary bands for engineers?" and the answer, built from an HR-only document, is cached. Another employee of the same tenant asks the same question and is served the cached answer, although retrieval would never have shown them that document. Prevented by **`acl_key`**: the user's groups, sorted and joined, or a hash of them. Users with the same groups can share entries; everyone else misses.

3. **Answers that ignore a prompt fix.** The team changes the system prompt to stop the assistant from promising refunds it can't guarantee. For days, until entries expire, cached answers written under the old prompt keep making those promises, and nobody can reproduce the problem with the new prompt. Prevented by **`prompt_version`** (and `model`, for the same reason when the model changes).

Two more columns from the article matter for incidents of a different kind: **`source_docs`**, so a corrected document invalidates the answers built from it right away instead of at expiry, and the **TTL**, as a backstop when invalidation misses something.

Test it like retrieval: the two-user test from [Retrieval access control](info:retrieval-access-control), run with the cache enabled, must still find no forbidden content.
