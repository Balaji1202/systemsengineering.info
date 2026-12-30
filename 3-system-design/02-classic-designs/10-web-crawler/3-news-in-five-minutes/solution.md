**Don't recrawl everything; poll the small set of pages that announce new articles.** Each news site has a few "discovery" pages: the front page, section pages, an RSS or Atom feed, a news sitemap. New articles appear there first.

**The numbers.** Say 5 discovery URLs per site, polled every 2 minutes (leaving 3 minutes to fetch the article and index it):

- 5,000 sites × 5 URLs / 120 s ≈ **210 requests per second**, on top of the main crawl's 1,650.
- Per site: 5 requests every 2 minutes, one every 24 seconds. That's well within politeness for a news site, and conditional requests (`If-None-Match`, `If-Modified-Since`) make most of them cheap `304`s.
- New articles: if each site publishes 100 articles a day, that's 500,000 articles per day, about 6 per second to fetch.

**Design changes:**

- A separate **high-priority lane** in the frontier for discovery URLs and freshly discovered articles, so they never wait behind the bulk crawl's backlog. Politeness still applies per host, shared between lanes: the per-host heap is the same, the news lane just gets first pick when a news host becomes eligible.
- Prefer **feeds and news sitemaps** over HTML front pages: they list new URLs with publication times and are small.
- Some sites support push (WebSub) or publish sitemaps with `lastmod`; use them where available to cut polling.
- Measure **time from publication to index** as the SLO for this lane ([SLOs](info:slos)), and alert on it, not on fetch rate.
