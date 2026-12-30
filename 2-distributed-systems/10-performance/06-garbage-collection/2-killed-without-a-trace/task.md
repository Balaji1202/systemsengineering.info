importance: 5

---

# Restarted with no error

A Java service on Kubernetes restarts a few times a day. Its logs end mid-request with no exception and no `OutOfMemoryError`. `kubectl describe pod` shows:

```
Last State:     Terminated
  Reason:       OOMKilled
  Exit Code:    137
```

The container's memory limit is 1 GiB. The service is started with `-Xmx1g`, and a dashboard shows its heap usage after GC is a stable 600 MB.

1. Explain what is happening. Why is there no `OutOfMemoryError`?
2. Why doesn't the stable 600 MB heap rule out a memory problem?
3. What would you change, and how would you verify it?
