importance: 5

---

# Now batch noisy notifications

A popular user gets 40 "someone liked your post" notifications an hour, and many turn notifications off entirely. Product wants: at most one "likes" push every 30 minutes per user, saying "Maya and 12 others liked your post". Login codes and order updates must not be affected.

Where in the pipeline does batching happen, what state does it need, and what happens if the batching component crashes?
