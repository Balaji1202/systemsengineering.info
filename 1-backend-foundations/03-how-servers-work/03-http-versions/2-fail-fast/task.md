importance: 4

---

# Fail fast instead of queueing

`PoolExhaustion.java` waits for a permit forever. Change it so a request waits at most 1 second for a connection; if it can't get one, it gives up (a real service would answer `503 Service Unavailable`). Print how many requests were served and how many were rejected, against `OkServer` with a 500 ms delay and a pool of 2.

Why can failing fast be better for users than waiting?
