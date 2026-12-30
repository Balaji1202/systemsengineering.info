importance: 5

---

# Deprovision a user

A customer's IdP sends your SCIM endpoint:

```
PATCH /scim/v2/Users/7d1f...  {"Operations":[{"op":"replace","value":{"active":false}}]}
```

Your app has: server-side sessions in Redis, refresh token families in Postgres, personal API tokens, pending invitations the user sent, scheduled exports the user owns, and a 15-minute JWT access token for the API.

Write the steps your handler takes, in order, and say for each how long the user can still act after the request arrives. Which step would you cut if you could only do two, and what's the worst-case remaining access then?
