**Do the arithmetic first.** 100 million messages at 50,000 per second take 2,000 seconds: **about 33 minutes**, no matter how many workers you add. "Exactly noon for everyone" isn't possible with this provider limit. That's the first thing to say, with the number.

**Options to offer:**

- **Start early and spread it:** begin at 11:45 and finish around 12:20, or order the send by time zone or by engagement (most active users first).
- **Raise the limit:** ask the provider for a higher quota ahead of the launch, or split across platforms (APNs for iOS and FCM for Android have separate limits, so the two halves run in parallel).
- **Use the in-app channel** for users who are online at noon: the in-app inbox and open connections aren't limited by a push provider.

**In the pipeline:**

- The segment is expanded ahead of time (an hour before), so at noon the workers only send.
- The provider adapter's **token bucket** paces the sends at the provider's limit. Without it, you'd get throttled with errors and retries, which is slower than pacing.
- The **promotional lane** carries the campaign; the transactional lane's reserved workers and a reserved slice of the provider quota (say 5,000 per second) keep login codes flowing during the 33 minutes.
- Waves and an abort switch: the first 1% goes out, someone checks the rendered message and the open rate, then the rest.

**Storage check:** 100 million delivery rows at ~200 bytes is 20 GB for one campaign. Partition the deliveries table by day so it can be dropped when the retention period ends.
