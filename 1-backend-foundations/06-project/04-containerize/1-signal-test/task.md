importance: 5

---

# Does SIGTERM reach the JVM?

Run the `scheduler:1.0` image twice, once as built (exec form) and once with the shell form forced:

```bash
docker run -d --name api-shell --entrypoint sh scheduler:1.0 -c 'java -cp "classes:lib/*" Api'
```

(Give both runs the `DATABASE_URL` and `PGPASSWORD` they need, and put them on the Compose network with `--network`.) For each, find out what process 1 is, time `docker stop`, look for `shutdown: draining` in the logs, and read the exit code with `docker inspect`. Then fix the shell version without changing it back to the exec form.
