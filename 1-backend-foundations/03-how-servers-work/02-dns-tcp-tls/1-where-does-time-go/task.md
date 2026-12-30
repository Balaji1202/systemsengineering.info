importance: 5

---

# Where does the time go?

A teammate says "the payments API is slow" and pastes this, from a server in the same region as the API:

```
dns:0.010 tcp:0.060 tls:0.130 ttfb:0.400
```

1. How long did each phase take?
2. Would reusing connections make this call much faster? What would you look at next?
3. A second paste, from a server on another continent: `dns:0.004 tcp:0.154 tls:0.306 ttfb:0.462`. What changed, and what would help here?
