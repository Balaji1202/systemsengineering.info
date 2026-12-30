Start the JVM with a recording that has no fixed duration:

```bash
java -XX:StartFlightRecording:name=always,settings=default,maxage=30m,maxsize=250m,disk=true \
     -cp out Search
```

`disk=true` keeps the data in a repository on disk, in chunks, and `maxage` and `maxsize` throw away the oldest chunks, so the recording never grows without bound. The JVM prints the command to dump it:

```
[0.114s][info][jfr,startup] Started recording 1.
[0.114s][info][jfr,startup] Use jcmd 59699 JFR.dump name=always filename=FILEPATH to copy recording data to file.
```

During or after the incident, copy what it has so far. The recording keeps running:

```
$ jcmd 59699 JFR.check
Recording 1: name=always maxsize=250.0MB maxage=30m (running)

$ jcmd 59699 JFR.dump name=always filename=/path/to/dump.jfr
Dumped recording "always", 3.7 MB written to: /path/to/dump.jfr
```

In a typical run (12 seconds of recording under the same load, about 2,600 requests per second), it pointed at the same line:

```
$ java ProfileByLine.java dump.jfr Search
samples 2105, in Search 99.5%, regex (inclusive) 11.8%
  80.8%  Search.sortKey:46
  11.7%  Search.handle:54
```

Differences from the `profile` recording:

- **Fewer samples.** `default` samples running threads about every 20 ms instead of every 10 ms: 2,105 samples in 12 seconds against 3,998 in 10. Enough for the big items; for a 2% line you'd want a longer window.
- **Fewer and cheaper events.** `default` is designed to be left on in production. It records GC, safepoints, locks held longer than a threshold, socket and file I/O above a threshold, and exceptions, but less detail per event than `profile`.
- **Most of the file was GC detail.** `jfr summary` showed 108,778 `jdk.GCPhaseParallel` events, about 2.9 MB of the 3.7 MB, because the unfixed service makes so much garbage. A busy service can fill 250 MB faster than 30 minutes; check how long your cap actually lasts.

Add `dumponexit=true,filename=/some/dir/` to also get a recording when the JVM exits normally (it won't help with `kill -9` or an out-of-memory kill by the kernel). In containers, write the repository and dumps to a mounted volume, or they vanish with the container.
