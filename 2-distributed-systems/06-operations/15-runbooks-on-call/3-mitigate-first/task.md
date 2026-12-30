importance: 4

---

# Mitigate or diagnose?

At 14:05, the error ratio of `POST /orders` jumps from 0.05 to 6 percent. You're on call. You know:

- A deploy of the orders API finished at 13:58.
- At 14:00, the payments team enabled a new fraud check that the orders API calls.
- The logs show `SocketTimeoutException` when calling the payments service.

Write down, in order, what you do in the first 10 minutes and why. Then say what you'd want to find out afterwards, once impact has stopped.
