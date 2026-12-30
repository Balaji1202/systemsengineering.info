importance: 5

---

# An authorization matrix test

Write a small orders API on `com.sun.net.httpserver.HttpServer` with two endpoints, `GET /orders/{id}` and `DELETE /orders/{id}`. Fake authentication with a fixed map of bearer tokens to users (`t-alice` and `t-bob` are customers, `t-admin` is an admin); a real service would [validate a token](info:jwt-validation) instead.

Rules: customers may read their own orders; admins may read any order and delete orders.

Then write the test: call every endpoint as anonymous, Alice, Bob and the admin, and assert the exact status code of each call. Decide the expected codes *before* you run it. Which calls should return `404` rather than `403`?
