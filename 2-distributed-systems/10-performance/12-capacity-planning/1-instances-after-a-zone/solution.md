1. **Rate per instance at target utilization.** The sustainable rate is 450; plan at about 65% of it: roughly **300 requests per second** per instance.

2. **Instances to carry the peak:** `6,000 / 300 = 20` instances must be serving.

3. **After losing a zone,** only two of three zones remain, so the two remaining zones must contain those 20 instances, plus one that may be down for a deploy: 21 instances across two zones, so **11 per zone** (rounding up).

4. **Total:** 11 per zone × 3 zones = **33 instances**.

Check: in normal operation, 33 instances share 6,000 req/s, about 180 each, 40% of the sustainable rate: lots of headroom, which is the price of surviving a zone. After a zone loss and one deploy, 21 instances carry 6,000, about 285 each: still below the 450 where the SLO breaks.

If 33 instances is too expensive, the options are to make each instance faster (an optimization that doubles throughput per instance halves the count), to accept degraded service during a zone outage (shed non-critical traffic), or to spread across more zones (with four zones, losing one leaves 75% of capacity instead of 67%).
