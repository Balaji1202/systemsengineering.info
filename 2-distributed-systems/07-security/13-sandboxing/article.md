# Running code you didn't write

Some products let users or a model **run code on your servers**: a data-analysis tool, a coding agent, a formula engine, user-defined job handlers. Then you are running untrusted code next to your own services and data. The code may be buggy, it may be hostile, and it may have been written by a model that an attacker manipulated.

This article is about the choice of **isolation**: what stands between that code and everything else you run. The next ones put a sandbox to work: [resource limits](info:resource-limits) bounds what each run may consume, and [egress control](info:egress-control) decides what it may reach.

```smart header="The AI side lives next door"
Why model-written code needs sandboxing in the first place, how prompt injection turns content into instructions, and how to scope an agent's tools are covered in aiengineering.info: [sandboxing](https://balaji1202.github.io/aiengineering.info/sandboxing.html), [prompt injection](https://balaji1202.github.io/aiengineering.info/prompt-injection.html) and [least privilege for tools](https://balaji1202.github.io/aiengineering.info/least-privilege.html). This chapter covers the systems side: the boundaries, the limits and the network.
```

## What you're defending against

Write the threat model first, in order of how often each happens:

1. **Accidents**: an infinite loop, a memory leak, a fork bomb, a full disk. By far the most common.
2. **Resource abuse**: cryptocurrency mining, using your CPUs as free compute, sending spam.
3. **Data theft**: reading other tenants' files, environment variables, credentials, the cloud metadata service.
4. **Lateral movement**: using your network position to attack internal services.
5. **Escape**: exploiting a kernel or runtime bug to break out and take over the host.

Levels 1 and 2 are solved by **limits**. Levels 3 and 4 by **isolation and network control**. Level 5 depends on the **strength of the boundary** itself.

## The isolation spectrum

Each step buys a stronger boundary, paid for in startup time, memory overhead and complexity:

| Technique | What it is | Boundary | Typical startup |
|---|---|---|---|
| Subprocess with limits | A child process with `ulimit`s and a timeout | Very weak: same user, same view of the system | milliseconds |
| Container | [Namespaces](info:namespaces), [cgroups](info:cgroups), seccomp, a non-root user, dropped capabilities | Moderate: the host kernel is shared | tens to hundreds of ms |
| User-space kernel (gVisor) | A kernel written in Go intercepts the program's system calls | Stronger: few calls reach the host kernel | hundreds of ms |
| MicroVM (Firecracker, Cloud Hypervisor) | Each sandbox is a tiny VM with its own kernel | Strong: hardware virtualization | roughly 100 to 200 ms, less from a snapshot |
| Full VM | An ordinary virtual machine | Strong | seconds |
| WebAssembly runtime | Code compiled to Wasm runs in a capability-based VM | Strong for what it can run | milliseconds |
| Separate machine or cloud account | Physical or account-level isolation | Strongest | minutes |

The startup figures are orders of magnitude from the projects' own descriptions and common experience, not measurements; they vary with image size and tuning.

![What sits between untrusted code and the host kernel](sandboxing-isolation-boundaries.svg)

The picture shows why the kernel matters. In a container, almost every system call the untrusted program makes goes straight to the **host kernel**, which is large and complex, and in which exploitable bugs are found regularly. One such bug lets the program out of its namespaces, and it then shares a machine with every other tenant. **gVisor** answers most system calls itself, in a memory-safe user-space kernel, and passes only a small, filtered set to the host. A **microVM** gives each sandbox its own guest kernel: a guest-kernel exploit compromises one disposable VM, and escaping further needs a bug in the hypervisor or the virtual machine monitor, a much smaller surface.

## Choosing by what you run and who supplies it

- **Your own code, your own users, nothing shared between tenants**: a hardened container is often enough.
- **Code written by a model or by users, on a multi-tenant platform**: at least gVisor, usually microVMs. A shared-kernel escape would put one tenant next to all the others.
- **Arbitrary code with high stakes**: microVMs plus strict network isolation, no credentials inside, short lifetimes and monitoring.
- **A task that fits a restricted language** (an expression language, a Wasm module, a query language): use it. The smallest attack surface is a runtime that can't express the dangerous thing at all.

Managed sandbox services exist for exactly this, built on microVMs or gVisor; using one transfers the hardest part, in [threat modeling](info:threat-modeling) terms.

## A container sandbox is a stack of controls

"Run it in Docker" isn't a sandbox until you've composed the pieces deliberately. Each control is one you've met, or will meet in the next articles:

1. **Namespaces**: its own PID, mount, network, UTS and IPC views.
2. **cgroups**: limits on memory, CPU and number of processes.
3. **A read-only root filesystem**, with a small, size-limited writable scratch area.
4. **A non-root user and no capabilities**: no mounting, no raw sockets, no creating devices.
5. **seccomp**: a filter that blocks system calls the program never needs, such as `mount`, `ptrace` or `kexec_load`. Docker applies a default profile; a sandbox can use a stricter one.
6. **Mandatory access control** (AppArmor or SELinux) where available.
7. **No network by default.**
8. **Ephemeral**: created for one run or one session, destroyed afterwards, never reused across users or tenants.
9. **A wall-clock timeout enforced from outside**, because code inside can't be trusted to stop itself.

[Resource limits](info:resource-limits) builds a supervisor around `docker run` with all of these, and attacks it. [Building a sandbox runner](info:sandbox-runner), a deep dive, assembles the same controls by hand from namespaces and cgroups, which is the best way to see what each one really does.

## No standing secrets inside

The sandbox should hold **no credentials worth stealing**. If the code must call an API or read data, either give it a **scoped, short-lived credential for this run only**, or, better, let it call a **gateway outside the sandbox** that holds the real credential and enforces policy, so the code never sees the secret. A sandbox with the production database password in its environment isn't a sandbox; it's a delivery mechanism.

## Cost, density and startup

Stronger isolation costs memory per sandbox and sometimes slower I/O. Platforms claw it back with **snapshots** (resume a pre-initialized microVM instead of booting it), **warm pools** of ready sandboxes, and short idle timeouts. The trade is explicit: spend the isolation budget where the risk is, and measure what it costs you.

```warn header="Common mistakes"
- Running model-written or user code inside the main application process.
- A plain shared-kernel container for hostile multi-tenant code, with no other layer.
- Reusing sandboxes across users, so files and state leak between them.
- Network access on by default.
- Credentials in the sandbox's environment.
- Timeouts enforced only inside the sandbox.
- No patching rhythm for the host kernel, the runtime and the images.
```

## Summary

- Running code you didn't write needs a threat model: accidents and abuse are common; data theft, lateral movement and escape are the serious ones.
- Limits handle accidents and abuse; isolation and network control handle theft and movement; the boundary's strength decides escapes.
- Containers share the host kernel. gVisor shrinks that exposure; microVMs give each sandbox its own kernel behind a hypervisor.
- Choose by who supplies the code and whether tenants share machines; prefer restricted runtimes when the task allows.
- A container sandbox is a deliberate stack: namespaces, cgroups, read-only root, non-root with no capabilities, seccomp, no network, ephemeral, and an external timeout.
- Keep secrets out of the sandbox; give it a per-run credential or a gateway.
