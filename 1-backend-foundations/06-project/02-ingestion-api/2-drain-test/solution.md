The route, added in `main` next to the others:

```java
server.createContext("/slow", wrap(ex -> {
    Thread.sleep(3000);
    send(ex, 200, "{\"slow\":\"done\"}");
}));
```

The script (start the API first and put its process id in `$PID`):

```bash
curl -s -w ' %{http_code}\n' localhost:8080/slow &     # in flight
sleep 0.5
kill -TERM $PID
sleep 0.2
curl -s -w ' %{http_code}\n' localhost:8080/readyz     # during the drain
wait                                                   # for the slow request
sleep 3
curl -s -w ' %{http_code}\n' localhost:8080/healthz    # after exit
```

Output:

```
{"status":"draining"} 503
{"slow":"done"} 200
 000
```

`000` is curl's way of saying it got no HTTP response at all: the connection was refused.

With `DRAIN_DELAY_MS=0` and `stop(0)`, the hook finishes in a few milliseconds and the JVM exits while the handler is still sleeping. Our run:

```
 000
curl exit=52
```

Exit code 52 is curl's "empty reply from server": the connection closed with no response at all. That's what every deploy would do to your users without a drain.
