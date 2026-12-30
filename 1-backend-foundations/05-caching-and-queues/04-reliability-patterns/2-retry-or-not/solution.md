1. **Retry**, with backoff and jitter. A `GET` is safe to repeat, and a timeout is often temporary. Keep the total within the caller's deadline.
2. **Retry**, with backoff and jitter, reusing the **same** key. A `503` is temporary, and the key makes a repeat harmless.
3. **Don't retry blindly.** A timeout doesn't tell you whether the payment happened: the request may have succeeded and only the reply was lost. Retrying can charge twice. Check the payment's status through another call (by order id, for example) before trying again, and fix the client to send idempotency keys.
4. **Don't retry.** The request itself is invalid; it will fail the same way every time. Return the error to the caller or dead-letter the work.
5. **Retry, after at least 30 seconds**, plus some jitter so all throttled clients don't return in the same instant. If 30 seconds exceeds the caller's deadline, fail now instead of waiting.
6. **Don't retry.** The user doesn't exist; asking again won't create them. (An exception: right after creating a user in a system with replica lag, a short retry can be reasonable. [Read consistency](info:read-consistency) covers why.)
