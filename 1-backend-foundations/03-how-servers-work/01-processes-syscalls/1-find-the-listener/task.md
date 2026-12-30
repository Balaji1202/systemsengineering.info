importance: 5

---

# Who owns port 8000?

Start `jwebserver -p 8000` in the Linux lab, in the background. Then, without looking at the command you just typed, find out from the outside:

1. the PID of the process listening on port 8000,
2. the file descriptor number of its listening socket,
3. how many threads it runs.

Make one request with `curl` while `strace` is attached, and point at the line where the server learns the new connection's fd.
