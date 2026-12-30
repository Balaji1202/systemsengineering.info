importance: 4

---

# Whose data is this?

This endpoint returns a user's dashboard in their language. The dashboard is expensive to build, so it's cached:

```java
String dashboard(long userId, String lang) {
    try (var r = pool.getResource()) {
        String key = "dashboard:" + lang;
        String v = r.get(key);
        if (v != null) return v;
        v = render(userId, lang);
        r.setex(key, 300, v);
        return v;
    }
}
```

What goes wrong in production? Fix the key. Then the product team adds a "compact layout" setting per user, read inside `render`. What else must change?
