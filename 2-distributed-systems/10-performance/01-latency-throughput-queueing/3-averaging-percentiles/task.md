importance: 4

---

# Average of p99s

Two hosts serve the same endpoint behind a load balancer. Host A gets 9,000 requests that take between 5 and 15 ms. Host B is slower and gets 1,000 requests that take between 150 and 250 ms.

A dashboard shows the "p99 across hosts" as the average of each host's p99. Write a program that generates both samples, then prints each host's p99, the average of the two, and the true p99 of all 10,000 requests. How far off is the dashboard?
