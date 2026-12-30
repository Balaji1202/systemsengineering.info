1. **Tools.** `search_documents` (read) finds the deck; `read_document` (read) loads it; `list_team_members` (read) resolves "my team" from the directory; `draft_email` (external). With the draft-and-send pattern, the run creates a draft and the user sends it from their own mail client, so the agent never holds a send permission at all.

2. **Identity checks.**
   - The API gateway authenticates the user through SSO.
   - Retrieval filters chunks by the user's principals inside the query. If the user isn't on the board deck's ACL, the deck is never retrieved, and the assistant says it found nothing.
   - The directory and mail connectors use the user's own OAuth token, so they can do only what the user can.
   - The run's capability (agent profile ∩ user's rights) must include `draft_email`; the harness checks it before the call.

3. **Trifecta.** All three: private data (the deck), untrusted content (the deck's text, which anyone who edited it could have written), and external communication (email). That's why the outbound step needs explicit confirmation.

4. **What the user sees.** The approval (or the draft itself) shows the exact recipients, resolved to addresses, the subject, and the full body, from the tool call's arguments, not from the model's description of them. Recipients outside the company are highlighted.

5. **The injected instruction.** Several layers, none of which relies on the model ignoring it:
   - If the profile allows only drafts, the worst case is a draft with an extra recipient, which the user sees before sending.
   - A policy rule can require approval for any external domain, or block external recipients for content from confidential sources.
   - The approval shows the external address, highlighted.
   - The attempt is logged; an alert on tool calls that a policy refused makes injection attempts visible.

   Note what doesn't help: a system prompt line saying "never email outside the company". It may work most of the time; the structural controls work every time.
