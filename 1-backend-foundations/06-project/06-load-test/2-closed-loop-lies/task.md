importance: 4

---

# Watch a closed-loop tester hide overload

Start the API with `POOL_SIZE=2`. Run a closed-loop test with Apache Bench (installed on macOS, `apache2-utils` on Debian):

```bash
echo '{"kind":"sleep","payload":{"ms":10}}' > body.json
ab -n 20000 -c 50 -p body.json -T application/json http://127.0.0.1:8080/jobs
```

Note the throughput and the latency percentiles it reports. Then run `LoadGen` at a rate somewhat *above* the throughput `ab` reported. Compare the two latency pictures and explain the difference.
