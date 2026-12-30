With three zones, place them **2, 2, 1**: two in A, two in B, one in C. Losing any one zone removes at most two nodes, leaving at least three, which is a majority of five. (3, 1, 1 would be wrong: losing the zone with three nodes leaves two.)

With only two zones, **no placement survives the loss of either zone.** Whichever zone holds three or more nodes takes the majority with it when it fails. You can choose which zone's failure you survive (put three in the more reliable one), or add a node in a third location, even a small one in another region, purely to vote. Two-zone setups are why "witness" or "tiebreaker" nodes exist.

Spreading across zones isn't free: every write now needs a cross-zone round trip to reach a majority. Within a region that's typically around a millisecond; across regions, tens of milliseconds, on every write.
