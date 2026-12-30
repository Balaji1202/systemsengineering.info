```java
import java.security.SecureRandom;
import java.util.Base64;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

public class RefreshTokens {
    record Token(String user, String family, boolean used) {}

    private final Map<String, Token> tokens = new ConcurrentHashMap<>();       // a table in production
    private final Map<String, Boolean> revokedFamilies = new ConcurrentHashMap<>();
    private final SecureRandom random = new SecureRandom();

    String login(String user) {
        return issue(user, UUID.randomUUID().toString());
    }

    // returns a new refresh token, or empty if the presented one must not be honored
    synchronized Optional<String> refresh(String presented) {
        Token t = tokens.get(presented);
        if (t == null || revokedFamilies.containsKey(t.family())) return Optional.empty();
        if (t.used()) {                                   // reuse: someone has a copy. Kill the whole family.
            revokedFamilies.put(t.family(), true);
            return Optional.empty();
        }
        tokens.put(presented, new Token(t.user(), t.family(), true));
        return Optional.of(issue(t.user(), t.family()));
    }

    private String issue(String user, String family) {
        byte[] b = new byte[32];
        random.nextBytes(b);
        String token = Base64.getUrlEncoder().withoutPadding().encodeToString(b);
        tokens.put(token, new Token(user, family, false));
        return token;
    }

    public static void main(String[] args) {
        var store = new RefreshTokens();
        String r1 = store.login("alice");
        String stolen = r1;                               // an attacker copies r1

        String r2 = store.refresh(r1).orElseThrow();      // the app refreshes normally
        System.out.println("app refreshes with r1:        " + (r2 != null ? "new token r2" : "refused"));
        System.out.println("thief replays r1:             " + store.refresh(stolen).map(t -> "new token").orElse("refused, family revoked"));
        System.out.println("app refreshes with r2:        " + store.refresh(r2).map(t -> "new token").orElse("refused, must log in again"));
    }
}
```

```
app refreshes with r1:        new token r2
thief replays r1:             refused, family revoked
app refreshes with r2:        refused, must log in again
```

The attacker is refused, and so is the app. That looks harsh, but the server can't tell which of the two holders of `r1` is legitimate: it only knows that a token was used twice, so a copy exists. Revoking the family ends both sessions; the real user logs in again, the attacker can't. Had the thief refreshed *first*, the same logic would catch the app's later use of `r1`, again revoking the thief's new token.

In production the store is a table (`token_hash`, `family_id`, `user_id`, `used_at`, `expires_at`). Store a **hash** of each token, never the token itself, so a database leak doesn't hand out live credentials. Add an absolute lifetime per family, and revoke all families of a user when their password changes.
