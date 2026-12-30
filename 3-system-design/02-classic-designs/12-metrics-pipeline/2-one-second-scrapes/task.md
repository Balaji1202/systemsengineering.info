importance: 4

---

# Now 1-second resolution

The SRE team wants to see short spikes that 10-second scrapes average away, and proposes scraping everything every second. Using the article's fleet (5,000 servers × 200 series) and 1.5 bytes per sample:

1. Compute samples per second and raw-tier storage per day at 60 s, 10 s and 1 s intervals.
2. What else in the pipeline changes at 1 s?
3. Propose a cheaper way to get what the SRE team actually needs.
