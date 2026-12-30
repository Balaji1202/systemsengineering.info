importance: 5

---

# What stops it?

For each problem, say which namespace prevents it, or whether a plain container (namespaces only) does nothing about it:

1. A process in the `orders` container tries to send `SIGKILL` to the database process running in another container on the same machine.
2. Two containers both want to listen on port 8080.
3. A container runs an infinite loop that allocates memory until the machine runs out.
4. A process in a container exploits a bug in the Linux kernel.
5. A container renames its host to `payments-prod` to confuse the logs of other services.
6. A container runs as root and reads `/etc/shadow` of the host.
