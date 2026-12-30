**Storage doesn't change.** A channel is still one conversation with one append-only log; a post is one append and one `seq`.

**Delivery does.** Pushing every post to 200,000 members means 200,000 registry lookups and gateway messages per post, most of them for members who aren't looking. Switch to **notify and fetch**, the same move as the hybrid in [A social news feed](info:news-feed):

- Online members who have the channel open get the message pushed (they're few).
- Other online members get a cheap, coalesced hint: "channel 77 has new messages, latest seq 5120". A burst of posts becomes one hint.
- Offline members get nothing pushed; they fetch from their cursor when they open the app. Push notifications for channels are opt-in and batched.
- Delivery fan-out is spread across many workers by member range, so one popular channel can't block the delivery queue for everyone else.

**Unread counts** come from cursors: `unread = channel.last_seq - member.read_up_to_seq`, computed on read. No per-member counter is updated per post.

**Receipts** don't scale and aren't wanted: drop per-member read receipts for channels and show an aggregate view count, updated approximately (a counter fed from read events, see [IDs, counters and leaderboards](info:ids-counters-leaderboards)).

**Reactions** are a hot key: thousands of members reacting to the same post within a minute. Aggregate counts per post in memory or with a sharded counter, and store per-user reactions separately so a user can undo theirs.

**Reads** of a popular channel's recent posts are the same few rows requested by thousands of clients: cache the latest page per channel.
