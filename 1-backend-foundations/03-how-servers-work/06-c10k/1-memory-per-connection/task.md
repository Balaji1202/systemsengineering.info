importance: 5

---

# How many connections fit?

Repeat the 10,000-connection experiment for the three designs on your machine and record threads, resident memory and file descriptors before and during.

Then answer, for each design: how much memory does one idle connection cost? A container for this service gets 2 GB of memory, of which you want to keep half for everything else. How many idle connections can one instance hold in each design, and what else would you have to change to get there?
