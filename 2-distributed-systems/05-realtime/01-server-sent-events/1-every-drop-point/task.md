importance: 5

---

# Test every drop point

One successful resume after event 23 proves little: bugs in resume code like to hide at the edges (the first event, the last one, the `done` event).

Write `ResumeSweep.java` that, for every drop point from 1 to 59, starts a new run, drops the connection after that many events, resumes with `Last-Event-ID`, and checks that the client received events 1 to 60 exactly once, in order. Reuse the methods from `SseClient`; move the code that starts a run into its own method so you can call it.
