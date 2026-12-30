importance: 4

---

# An honest Retry-After

The token-bucket script answers only "yes" or "no", so a server using it can only guess at `Retry-After`. Change the script to return `0` when the request is allowed, and otherwise the number of milliseconds until one token will be available. Then turn that into a `Retry-After` value in whole seconds.

Test it with a bucket of capacity 3 refilled at 2 tokens per second: send 4 requests at once, then one more 300 ms later, and print what each would get.
