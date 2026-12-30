importance: 5

---

# Write a retry loop

Write a generic method:

```java
static <T> T retryWithBackoff(Callable<T> call, Predicate<Exception> retryable,
                              int maxAttempts, Duration base, Duration cap, Duration budget) throws Exception
```

It should:

- return the first successful result,
- rethrow at once an exception that `retryable` rejects,
- wait with exponential backoff and full jitter between attempts (`base`, `2 * base`, `4 * base`, ... never above `cap`),
- give up after `maxAttempts`, or earlier if the next wait would go past the total time `budget`, rethrowing the last exception.

Test it 100 times against a call that fails with a retryable error 70% of the time, with 5 attempts, a 10 ms base, a 200 ms cap and a 1 second budget. Before running it, work out roughly how many of the 100 should succeed. Then check that a non-retryable error is attempted only once.
