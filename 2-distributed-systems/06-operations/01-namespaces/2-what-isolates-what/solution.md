1. **PID namespace.** The database process isn't in the `orders` container's process list at all, so it has no PID to signal.
2. **Network namespace.** Each container has its own port space; the two port 8080s are different sockets.
3. **Nothing.** Namespaces limit what a process sees, not what it uses. A memory limit needs a cgroup, covered in [cgroups](info:cgroups).
4. **Nothing.** All containers share the host kernel. A kernel exploit can escape every namespace. Running untrusted code safely needs a sandbox (gVisor) or a VM (Firecracker); see [Sandboxing](info:sandboxing).
5. **UTS namespace.** The new hostname is visible only inside that container.
6. **Mount namespace** (plus the changed root): the container sees its image's `/etc`, not the host's. But if a mount exposes the host filesystem, or the process escapes, it's root on the host, because without a user namespace container root *is* host root. Run as a non-root user.
