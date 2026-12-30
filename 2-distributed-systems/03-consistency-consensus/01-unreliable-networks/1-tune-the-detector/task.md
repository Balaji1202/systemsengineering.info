importance: 4

---

# Tune the detector

Copy `FailureDetector.java` from the article and change the network:

1. Make stalls ten times more frequent (2 percent of messages instead of 0.2 percent). What happens to the false-alarm rate at each timeout?
2. Put stalls back to 0.2 percent, but make the normal delay 20 ms instead of 5 ms. Which timeouts are affected now, and which aren't?

From the two experiments, say what actually decides how short a timeout can safely be: the typical delay, or the tail.
