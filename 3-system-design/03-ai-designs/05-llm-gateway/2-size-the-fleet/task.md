importance: 4

---

# Size the gateway fleet

Peak traffic is 500 requests per second, and a request streams for 15 seconds on average. A load test showed that one gateway instance comfortably holds 2,500 open streams (memory for buffers is the limit, not CPU).

1. How many streams are open at peak?
2. How many instances do you need, spread over three availability zones, so that losing a whole zone at peak still leaves enough capacity?
3. A new agent feature doubles the average stream duration to 30 seconds without changing the request rate. What changes?
