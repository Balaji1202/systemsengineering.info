Process 1, from inside the container:

```bash
docker exec api-shell sh -c 'cat /proc/1/cmdline | tr "\0" " "'
```

```
sh -c java -cp "classes:lib/*" Api
```

Then:

```bash
time docker stop api-shell
docker logs api-shell | grep -E "draining|cleanly"
docker inspect api-shell --format '{{.State.ExitCode}}'
```

Our results:

| | exec form | shell form |
|---|---|---|
| process 1 | `java` | `sh` |
| `docker stop` took | about 1 s | 10.05 s |
| `shutdown: draining` logged | yes | no |
| exit code | 143 (`SIGTERM`) | 137 (`SIGKILL`) |

The fix without the exec form is `exec`: `sh -c 'exec java -cp "classes:lib/*" Api'`. The shell replaces itself with the JVM, which becomes process 1 and receives the signal. Remove the containers afterwards with `docker rm`.
