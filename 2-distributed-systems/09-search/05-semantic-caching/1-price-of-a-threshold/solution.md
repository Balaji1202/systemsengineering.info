Only the 700,000 requests the exact cache misses reach the semantic cache, and each of them pays for an embedding call: 700,000 × $0.0001 = **$70** a month, at either threshold.

**At 0.75:**

- Served from the semantic cache: 25% of 700,000 = 175,000 requests, saving 175,000 × $0.01 = $1,750.
- Wrong answers: 4% of 175,000 = 7,000, costing 7,000 × $5 = $35,000.
- Net: $1,750 − $70 − $35,000 = **−$33,320** a month.

**At 0.85:**

- Served: 10% of 700,000 = 70,000, saving $700.
- Wrong answers: 0.2% of 70,000 = 140, costing $700.
- Net: $700 − $70 − $700 = **−$70** a month.

Neither threshold pays. At 0.75 the wrong answers cost twenty times what the cache saves; at 0.85 the savings exactly cover the wrong answers, and the embedding calls tip it negative. Keep the exact cache and prompt caching, and skip the semantic cache for this product.

The numbers change the conclusion in other settings: a model call costing $0.10, wrong answers that are cheap (a suggestion the user can ignore), or a verification step that catches most wrong hits for less than they cost. That's the point of the exercise: the threshold is a business decision with a price, not a similarity number that "looks about right". Also note the error rate measured on labeled pairs has uncertainty; with a few hundred pairs, 0.2% could easily be 0.5% in production.
