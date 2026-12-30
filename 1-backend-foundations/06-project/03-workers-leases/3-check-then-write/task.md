importance: 4

---

# Why "check, then write" fails

A colleague proposes a simpler completion:

```java
if (stillOwnLease(job)) {          // SELECT lease_owner, attempts FROM jobs WHERE id = ?
    markSucceeded(job, result);    // UPDATE jobs SET status = 'succeeded', result = ? WHERE id = ?
}
```

Write a timeline, with two workers and the database, in which this corrupts a job's result. Then say which single change fixes it.
