importance: 4

---

# A strict validator by hand

To understand what the library does, write the correct validator yourself with only the JDK and Jackson: `validate(String token, String neededScope)` returns a status (`200`, `401` or `403`) and a reason. Allow only RS256, choose the key by `kid` from a map of trusted keys, and check issuer, audience (a string or an array), required `exp`, `nbf`, a 30-second leeway, and the scope.

Before running, write down the expected result for each of these tokens: wrong issuer; missing `exp`; `nbf` ten minutes ahead; `nbf` ten seconds ahead; an unknown `kid`; `aud` as an array that contains your API; a valid token without the `orders:read` scope; and the string `not.a.token`.
