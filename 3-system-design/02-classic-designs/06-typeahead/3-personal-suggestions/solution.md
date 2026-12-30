**Storage.** Recent searches are tiny: keep the last 50 queries per user. Two reasonable places:

- **On the client** (local storage, synced with the account): zero server cost, works offline, naturally private. Lost when the user changes device, unless synced.
- **On the server**, in a key-value store keyed by user ID (a Redis list capped at 50 entries, [Redis](info:redis)), written asynchronously when a search is submitted. Needed if history must follow the user across devices.

**Request flow.** Keep the global path unchanged and cacheable, and merge personal results separately:

1. The client asks the global endpoint (`/suggest?q=ap`), still served from the edge for short prefixes.
2. In parallel, it filters its local recent searches by prefix, or calls a small personal endpoint (`/suggest/recent?q=ap`) that is never cached publicly (`Cache-Control: private`).
3. The client shows matching recent searches first, then global suggestions with duplicates removed.

**The edge cache survives** because the personalized part never goes into the shared response. If you merged on the server instead, every response would be per user, the edge would stop absorbing traffic, and the 200,000 requests per second would all reach your servers.

**Privacy.** Let users delete their history, never use one user's recent searches in anyone else's suggestions, and expire entries after a retention period.
