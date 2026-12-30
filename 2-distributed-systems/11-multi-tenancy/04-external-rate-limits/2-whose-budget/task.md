importance: 3

---

# Whose budget is it?

For each limit below, from three made-up providers, say what the bucket key should be, whether one tenant can affect others through it, and how your scheduler should treat it.

1. "Each app may call `messages.list` 50 times per minute per workspace."
2. "Each API project has a quota of 20,000 requests per minute across all users."
3. "Each org may make 100,000 API requests per rolling 24 hours, shared by all integrations the org has installed."
4. "At most 25 concurrent requests per access token."
5. "Search endpoints: 10 requests per minute per user."
