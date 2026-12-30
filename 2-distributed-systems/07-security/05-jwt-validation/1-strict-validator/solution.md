```java
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import java.nio.charset.StandardCharsets;
import java.security.*;
import java.util.*;

public class StrictValidator {
    record Result(int status, String reason, String subject) {}

    static final ObjectMapper JSON = new ObjectMapper();
    static final Base64.Decoder D64 = Base64.getUrlDecoder();
    static final String ISS = "https://idp.example", AUD = "orders-api";
    static final long LEEWAY = 30;

    final Map<String, PublicKey> trustedKeys;          // kid -> key, from OUR configuration or JWKS

    StrictValidator(Map<String, PublicKey> trustedKeys) { this.trustedKeys = trustedKeys; }

    Result validate(String token, String neededScope) {
        try {
            String[] p = token.split("\\.", -1);
            if (p.length != 3) return new Result(401, "malformed", null);
            JsonNode h = JSON.readTree(D64.decode(p[0]));
            JsonNode c = JSON.readTree(D64.decode(p[1]));

            String alg = h.path("alg").asText();
            if (!alg.equals("RS256")) return new Result(401, "algorithm " + alg + " not allowed", null);
            PublicKey key = trustedKeys.get(h.path("kid").asText(""));
            if (key == null) return new Result(401, "unknown kid", null);
            Signature s = Signature.getInstance("SHA256withRSA");
            s.initVerify(key);
            s.update((p[0] + "." + p[1]).getBytes(StandardCharsets.US_ASCII));
            if (!s.verify(D64.decode(p[2]))) return new Result(401, "bad signature", null);

            long now = System.currentTimeMillis() / 1000;
            if (!ISS.equals(c.path("iss").asText(null))) return new Result(401, "wrong issuer", null);
            JsonNode aud = c.path("aud");
            boolean forUs = aud.isArray()
                    ? java.util.stream.StreamSupport.stream(aud.spliterator(), false).anyMatch(a -> a.asText().equals(AUD))
                    : AUD.equals(aud.asText(null));
            if (!forUs) return new Result(401, "wrong audience", null);
            if (!c.has("exp")) return new Result(401, "no exp", null);
            if (c.get("exp").asLong() + LEEWAY < now) return new Result(401, "expired", null);
            if (c.has("nbf") && c.get("nbf").asLong() - LEEWAY > now) return new Result(401, "not yet valid", null);

            String sub = c.path("sub").asText(null);
            Set<String> scopes = Set.of(c.path("scope").asText("").split(" "));
            if (neededScope != null && !scopes.contains(neededScope)) return new Result(403, "missing scope " + neededScope, sub);
            return new Result(200, "ok", sub);
        } catch (Exception e) {
            return new Result(401, "malformed (" + e.getClass().getSimpleName() + ")", null);
        }
    }

    // ---- a test bench: mint tokens and run them through ----
    static final Base64.Encoder B64 = Base64.getUrlEncoder().withoutPadding();

    static String sign(PrivateKey k, String kid, Map<String, Object> claims) throws Exception {
        String input = B64.encodeToString(JSON.writeValueAsBytes(Map.of("alg", "RS256", "kid", kid)))
                + "." + B64.encodeToString(JSON.writeValueAsBytes(claims));
        Signature s = Signature.getInstance("SHA256withRSA");
        s.initSign(k);
        s.update(input.getBytes(StandardCharsets.US_ASCII));
        return input + "." + B64.encodeToString(s.sign());
    }

    static Map<String, Object> claims(Object... kv) {
        long now = System.currentTimeMillis() / 1000;
        var m = new LinkedHashMap<String, Object>(Map.of("iss", ISS, "aud", AUD, "sub", "user-42",
                "exp", now + 300, "scope", "orders:read"));
        for (int i = 0; i < kv.length; i += 2) {
            if (kv[i + 1] == null) m.remove((String) kv[i]); else m.put((String) kv[i], kv[i + 1]);
        }
        return m;
    }

    public static void main(String[] args) throws Exception {
        var g = KeyPairGenerator.getInstance("RSA");
        g.initialize(2048);
        KeyPair idp = g.generateKeyPair();
        var v = new StrictValidator(Map.of("k1", idp.getPublic()));
        long now = System.currentTimeMillis() / 1000;
        PrivateKey k = idp.getPrivate();

        var cases = new LinkedHashMap<String, String>();
        cases.put("valid", sign(k, "k1", claims()));
        cases.put("wrong issuer", sign(k, "k1", claims("iss", "https://evil.example")));
        cases.put("missing exp", sign(k, "k1", claims("exp", null)));
        cases.put("nbf in 10 minutes", sign(k, "k1", claims("nbf", now + 600)));
        cases.put("nbf in 10 seconds", sign(k, "k1", claims("nbf", now + 10)));
        cases.put("unknown kid", sign(k, "k2", claims()));
        cases.put("aud as an array", sign(k, "k1", claims("aud", List.of("billing-api", AUD))));
        cases.put("no orders:read scope", sign(k, "k1", claims("scope", "profile")));
        cases.put("garbage", "not.a.token");
        for (var e : cases.entrySet()) {
            Result r = v.validate(e.getValue(), "orders:read");
            System.out.printf("%-22s %d %s%n", e.getKey(), r.status(), r.reason());
        }
    }
}
```

```
valid                  200 ok
wrong issuer           401 wrong issuer
missing exp            401 no exp
nbf in 10 minutes      401 not yet valid
nbf in 10 seconds      200 ok
unknown kid            401 unknown kid
aud as an array        200 ok
no orders:read scope   403 missing scope orders:read
garbage                401 malformed (JsonParseException)
```

Points worth noticing:

- The algorithm check comes **before** anything uses a key, and the key comes from `trustedKeys`, never from the token.
- `nbf` ten seconds ahead passes because of the leeway; ten minutes doesn't. Leeway exists for clock skew between servers, so keep it small.
- The scope failure is the only `403`: the caller is known, just not allowed. Everything else is `401`.
- In production, log the precise reason but return a generic body. Telling an attacker "wrong audience" helps them.
