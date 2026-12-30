1. **Isolate the tenant.** Give the big workspace its own partition, on its own machine (or several). The routing table says "workspace 7 lives on shard 12", and everyone else stays hashed. Cost: a special case in routing and operations, but every query stays inside one partition. This is what most multi-tenant products do for their largest customers.

2. **Partition that tenant more finely.** For the big workspace only, partition by `(workspace_id, channel_id)` so its channels spread over several partitions. Channel queries still touch one partition. Cost: workspace-wide queries for that tenant (search, export) now scatter over its partitions, and the routing logic must know which workspaces are split.

Salting (adding a random suffix) would also spread the writes, but every read, including "latest 50 messages of a channel", would then have to query all salted variants and merge them. That's a bad trade when reads are as hot as writes. Caching helps reads of popular channels, not the write load.

Whatever you choose, you need per-partition metrics to see the skew in the first place: an average over all partitions would show a healthy system.
