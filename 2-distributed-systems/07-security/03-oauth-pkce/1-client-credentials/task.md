importance: 4

---

# A token for a batch job

A nightly report job has no user; it calls the orders API as itself. In the Keycloak realm from the walkthrough, create a **confidential** client `report-job` that can use the client credentials grant and nothing else. Get a token for it with `curl`, decode the payload, and answer:

1. Who is the `sub`? What does `azp` say?
2. Did you get a refresh token? Why does that make sense?
3. Where should the client secret live, and what would be better than a secret?
