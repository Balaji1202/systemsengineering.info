importance: 4

---

# Run out of file descriptors

Write `FdLeak.java`: open `/etc/hostname` again and again with `new FileInputStream(...)`, keep every stream in a list, and never close them. When opening fails, print how many you opened and the exception.

Run it in the Linux lab with a low limit:

```bash
ulimit -n 256
java FdLeak.java
```

Why is the number you get a little below 256? And in a real service, how would you tell this kind of leak apart from a service that simply has many connections?
