1. Using `1 − 0.99ⁿ`:
   - catalog: 1 call, so 1%.
   - pricing: 10 calls, so `1 − 0.99¹⁰ ≈ 9.6%`.
   - reviews: 1 call, so 1%.

   About `1 − 0.99¹² ≈ 11.4%` of page views hit at least one p99 call from some service.

2. It depends on two things: how often a page hits the slow call, and how slow it is. Reviews is the slowest (300 ms) but hits only 1% of pages. Pricing is faster (80 ms) but hits almost 10% of pages, so for about one page in ten, pricing's tail sets the page's latency. If the page's goal is, say, "p90 under 150 ms", pricing's tail is the one that breaks it.

   Two good moves: batch the 10 pricing calls into one request for all 10 products (now it's 1 call, and 1%), and give reviews a short timeout with a fallback ("reviews unavailable") so its 300 ms tail can't hold the whole page.
