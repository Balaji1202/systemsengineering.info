There's no single right answer; what matters is that each requirement is specific enough to test and that you can rank them. One version:

**Banking app**

1. **Correctness and durability:** a confirmed transfer is never lost or applied twice.
2. **Security and auditability:** every action is authenticated, authorized and logged.
3. **Availability:** balances and transfers work 99.95% of the time.

Sacrificed first: availability. If the ledger is unsure, refusing a transfer ("try again later") is better than applying it twice.

**Video streaming**

1. **Playback start time:** first frame within 2 seconds for most viewers.
2. **No rebuffering** once playing, adapting quality to the network.
3. **Availability of the catalog and playback**, especially at peak evening hours.

Sacrificed first: freshness and consistency of everything around the video. A "continue watching" row that's a few minutes stale, or view counts that lag, are fine.

**Team chat**

1. **Delivery latency:** a message appears for online members within a second.
2. **No lost messages, no duplicates, correct order within a channel.**
3. **Multi-device sync:** phone and laptop agree after reconnecting.

Sacrificed first: presence and typing indicators. They can be late, approximate or missing during an incident without harming the product's core promise.

Notice the pattern: each product has one thing it must never get wrong, and several things it may degrade. Naming which is which is half of a design.
