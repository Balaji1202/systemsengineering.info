```text
# ADR-003: Redirect with 302 and a short CDN cache, not 301

Status: Accepted

## Context
Redirects are 99% of our traffic: ~4,000/s on average, ~20,000/s at peak.
Product needs click counts per link, and Trust & Safety must be able to
disable a malicious link within 5 minutes. A 301 may be cached by browsers
indefinitely; we can't purge browser caches.

## Decision
Respond to GET /{code} with 302 Found and Cache-Control: public, max-age=60.
The CDN caches each redirect for up to 60 seconds; browsers don't keep it.
Clicks are counted from redirect-service events (CDN hits are counted from
CDN logs, aggregated hourly).

## Alternatives considered
- 301 Moved Permanently: fewest requests, but clicks from returning browsers
  are invisible, and a disabled link keeps working for anyone who cached it.
  Fails the takedown requirement.
- 302 with no caching: every click reaches our servers (~20,000/s at peak);
  works, but costs more servers and loses the edge's protection against a
  viral link.
- 307: same caching behavior as 302 for our purposes; 302 is universally
  understood by clients and crawlers.

## Consequences
- Takedowns take effect within ~60 seconds, plus a CDN purge for urgent cases.
- Click counts are complete but delayed by up to an hour for CDN-served hits.
- Redirect fleet sized for cache misses, not the full peak.
- Revisit if CDN cost per request becomes significant, or if analytics moves
  to a third-party service.
```

The important parts: numbers in the context, the requirement that eliminated `301` (takedown), and a concrete trigger for revisiting the decision.
