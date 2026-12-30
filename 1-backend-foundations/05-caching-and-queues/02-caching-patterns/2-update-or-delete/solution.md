Each request does two steps, and nothing makes the pair atomic:

1. A updates the database: name = "Lamp".
2. B updates the database: name = "Desk lamp". This is the final value.
3. B writes "Desk lamp" into the cache.
4. A, which was paused (a garbage-collection pause, a slow network hop, a busy thread), finally writes "Lamp" into the cache.

The database says "Desk lamp" and the cache says "Lamp". Nothing will correct it until the key's TTL expires, and every reader sees the wrong name until then. Without a TTL, it stays wrong forever.

With a delete, step 3 and step 4 both delete the key. Deletes in any order leave the same result, an empty key, and the next read loads the current value from the database, the source of truth.

Deleting isn't perfect either. A reader that loaded the *old* value just before the update can write it into the cache just after the delete. That window is much smaller (the read must start before the write and finish after it), and the TTL bounds the damage. Some systems delete twice, a second time a moment later, to close it further.
