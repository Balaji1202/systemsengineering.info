1. **Volume.**
   - Turns: 2,000 × 5 × 4 = **40,000 per day**.
   - Model calls: 40,000 × 3 = **120,000 per day**.
   - Input tokens: 120,000 × 10,000 = **1.2 billion per day**.
   - Output tokens: 120,000 × 600 = **72 million per day**.

2. **Cost.** Input: 1,200 million × $2 / million = $2,400. Output: 72 × $10 = $720. Total **about $3,100 per day**, or about **$1.56 per daily user**. Over 22 working days, roughly $69,000 a month.

3. **Peak.** 120,000 calls over 10 hours (36,000 s) is 3.3 calls per second; with a peak factor of 3, **about 10 calls per second**. That's 10 × 10,000 × 60 = **6 million input tokens per minute** at peak. Small for the web tier, but compare it with your organization's provider limit for that model.

4. **Levers.**
   - **Caching the prefix:** 4,000 of 10,000 input tokens (40%) become cache reads at a tenth of the price. Saving: 0.4 × 0.9 × $2,400 ≈ **$860 per day**.
   - **Fewer passages:** cutting 2,500 of 10,000 input tokens removes 25% of the input bill: 0.25 × $2,400 = **$600 per day** (applied after caching, a little less). It also makes calls faster, and you must check it on the eval set, since fewer passages can mean a missed answer.

   Caching is the bigger lever here and costs nothing in quality, which is why it comes first. Both together bring the day to roughly $1,800 to $1,900. A third lever is routing: if a small model handled one of the three calls (query rewriting, say), that call's cost would almost disappear.

   Writing the assumptions down is the main point: when someone challenges the number, you change one line, not the whole estimate.
