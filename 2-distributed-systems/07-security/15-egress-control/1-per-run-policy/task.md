importance: 4

---

# A policy per run

The egress proxy in the article has one allow-list for everyone. Change it so the proxy knows **which run** is asking: the supervisor generates a random token for each run, registers it with that run's tenant and allow-list, and gives the token to the sandbox as proxy credentials (`curl -x ... -U run:<token>` sends it in a `Proxy-Authorization: Basic` header). Unknown or missing tokens get `407`; destinations outside the run's list get `403`; every log line names the run and tenant.
