One row per person, and one row per external identity, keyed by `(issuer, subject)`:

```sql
CREATE TABLE users (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    display_name text NOT NULL,
    email        text,                       -- contact address, not an identifier
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE identities (
    issuer         text   NOT NULL,          -- iss
    subject        text   NOT NULL,          -- sub
    user_id        bigint NOT NULL REFERENCES users(id),
    email_at_login text,                     -- what the provider said, for support
    email_verified boolean NOT NULL DEFAULT false,
    linked_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (issuer, subject)
);
```

1. Login looks up the verified token's `iss` and `sub`, and nothing else:

   ```sql
   SELECT u.id, u.display_name FROM identities i JOIN users u ON u.id = i.user_id
   WHERE i.issuer = 'https://accounts.google.com' AND i.subject = '1094217712345';
   ```

   The issuer is part of the key because `sub` is only unique within one issuer: the same string at another provider is a different person.

2. Link only from inside an authenticated session: Alice, already signed in with Google, clicks "Connect company account", completes a second OIDC login, and you insert the new `(iss, sub)` with her `user_id`. Never link automatically because two providers report the same email; that's the takeover bug from the article. If a login arrives for an unknown `(iss, sub)` whose email matches an existing user, create a new user or ask the person to sign in with their existing method first.

3. Nothing breaks. The identity row still matches by `(iss, sub)`; you update `email_at_login` and, if you like, offer to update the contact address in `users`. Had you keyed users by email, the change would have looked like a brand-new user, and a reassigned address would have handed the old account to a stranger.
