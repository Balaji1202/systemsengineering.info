importance: 3

---

# How many sandboxes per host?

You plan to run model-written code in microVMs on hosts with 64 vCPUs and 256 GB of memory. Each microVM gets 512 MB of memory and is limited to half a vCPU; the virtualization overhead is roughly 30 MB per VM; the host keeps 16 GB and 4 vCPUs for itself. Runs last 20 seconds on average and you expect a peak of 120 runs started per second.

1. How many sandboxes fit on one host, by memory and by CPU?
2. How many sandboxes are busy at peak, and how many hosts do you need?
3. What changes if you keep a warm pool of 20 percent extra sandboxes ready?
