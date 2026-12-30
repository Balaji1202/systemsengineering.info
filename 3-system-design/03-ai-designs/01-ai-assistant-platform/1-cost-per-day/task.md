importance: 5

---

# Estimate the cost per day

A smaller company wants the same assistant. Its numbers:

- 2,000 daily users, 5 conversations each, 4 turns per conversation.
- The agent averages 3 model calls per turn.
- Each call sends 10,000 input tokens: 4,000 of system prompt and tool definitions, 5,000 of retrieved passages, 1,000 of history. It gets 600 output tokens back.
- Use the article's illustrative prices: $2 per million input tokens and $10 per million output tokens. Assume cached input tokens cost a tenth of the normal price.
- Usage is concentrated in 10 working hours, with a peak factor of 3.

Compute:

1. Turns, model calls, input tokens and output tokens per day.
2. The cost per day, and per daily user.
3. Peak model calls per second and input tokens per minute (to check against a provider rate limit).
4. The saving from caching the 4,000-token prefix, and from cutting retrieved passages to 2,500 tokens after reranking. Which lever is bigger?
