An explicit allow-list of editable fields, and every other value copied from the current user, never from the body:

```java
import com.fasterxml.jackson.databind.ObjectMapper;

import java.util.Map;
import java.util.Set;

public class ProfileUpdate {
    record User(String name, String displayName, String timezone, String role) {}

    static final Set<String> EDITABLE = Set.of("displayName", "timezone");   // the allow-list

    static User apply(User current, Map<String, Object> body) {
        for (String field : body.keySet()) {
            if (!EDITABLE.contains(field)) throw new IllegalArgumentException("field not editable: " + field);
        }
        return new User(current.name(),
                (String) body.getOrDefault("displayName", current.displayName()),
                (String) body.getOrDefault("timezone", current.timezone()),
                current.role());                                          // never from the body
    }

    public static void main(String[] args) throws Exception {
        var json = new ObjectMapper();
        var alice = new User("alice", "Alice", "UTC", "customer");
        for (String body : new String[]{
                "{\"displayName\": \"Alice D.\"}",
                "{\"displayName\": \"Alice\", \"role\": \"admin\"}"}) {
            try {
                @SuppressWarnings("unchecked")
                Map<String, Object> m = json.readValue(body, Map.class);
                System.out.println(body + " -> " + apply(alice, m));
            } catch (IllegalArgumentException e) {
                System.out.println(body + " -> 400 " + e.getMessage());
            }
        }
    }
}
```

```
{"displayName": "Alice D."} -> User[name=alice, displayName=Alice D., timezone=UTC, role=customer]
{"displayName": "Alice", "role": "admin"} -> 400 field not editable: role
```

Rejecting unknown fields is the safer default: a client that sends `role` is either buggy or probing, and a `400` tells you so in the logs. Silently ignoring them also works, but hides both cases. Either is fine; what's not fine is binding the body straight onto the entity. With Jackson and a dedicated request record (`record ProfilePatch(String displayName, String timezone)`), `FAIL_ON_UNKNOWN_PROPERTIES` gives you the rejecting behavior. It is on in a plain `ObjectMapper`, but Spring Boot turns it off in the mapper it configures, so check which one you have.
