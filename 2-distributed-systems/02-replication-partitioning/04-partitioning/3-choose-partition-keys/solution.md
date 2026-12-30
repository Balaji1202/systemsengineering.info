**Partition by `workspace_id`** (hashed, so workspaces spread evenly), with `(channel_id, created_at)` as the clustering order within a partition.

- Latest 50 messages of a channel: one partition (the channel's workspace), one index range. The query is fast if the client knows the workspace, which it always does.
- Keyword search within a workspace: one partition (though full-text search usually lives in a separate search index anyway; see [full-text search](info:full-text-search)).
- Admin export by date range: one partition, a range scan by time.

Every important query is per workspace, so they all prune. Tenant isolation, moving a big customer to its own machine, and deleting a customer's data also become easy.

What gets slower: **anything across workspaces**, for example a global "messages per day" metric or a user who belongs to several workspaces wanting one combined unread view. Those scatter across every partition; serve them from an analytics copy or by querying each workspace. The other risk is **skew**: one workspace with 100,000 employees is far bigger than the rest. The next task deals with that.

`channel_id` would also work as a key and spreads load more finely, but the workspace-wide queries (search, export) would then scatter.
