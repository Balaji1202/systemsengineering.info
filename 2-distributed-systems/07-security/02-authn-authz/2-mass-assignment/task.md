importance: 4

---

# Stop mass assignment

`PATCH /me` lets users change their profile. The handler parses the JSON body into a map and copies every field onto the user. Write `apply(User current, Map<String, Object> body)` so that only `displayName` and `timezone` can change, and a body that tries to set `role` is rejected with a `400`.

```java
record User(String name, String displayName, String timezone, String role) {}
```

Should unknown fields be ignored or rejected? Decide, and say why.
