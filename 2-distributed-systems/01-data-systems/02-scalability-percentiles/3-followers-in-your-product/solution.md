**Fan-out on write**: one counter update per member per message. A 20-member channel costs 20 small writes per message, which is fine. A 40,000-member channel costs 40,000 writes per message; a busy announcement thread with a message every few seconds becomes tens of thousands of writes per second for one channel.

**Fan-out on read**: one query per channel per user when they open the app (`count(*) WHERE channel = ? AND id > last_read`). Cheap if there's an index on `(channel_id, id)` and the unread count is small; it gets slower for a user who belongs to hundreds of channels, and the count query on a huge channel touches many rows if the user has been away.

**A rule**: fan out on write for channels under some size (say 1,000 members), and compute on read for larger ones, capping the count ("99+") so the query stops early. The load parameter that matters is channel membership, and it's heavily skewed, so one approach for all channels is wrong for some of them.
