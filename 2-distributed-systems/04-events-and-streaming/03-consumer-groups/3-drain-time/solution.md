Work per partition: each partition receives 800 / 4 = 200 events per second.

1. **4 consumers**: one per partition, each processing 250 against 200 arriving, so each partition drains at 50 per second. Each has 15,000 to clear: 15,000 / 50 = **300 seconds**, 5 minutes.
2. **2 consumers**: each owns two partitions, 400 arriving against 250 processed. Capacity is below the arrival rate: the backlog **never drains**; it grows by 150 per second per consumer.
3. **6 consumers**: only 4 can own a partition; 2 sit idle. Same as case 1: **300 seconds**. More consumers than partitions doesn't help.
4. The busy partition drains at 50 per second: 30,000 / 50 = **600 seconds**. The other three (10,000 each) finish after 200 seconds. Total lag goes to zero only after 10 minutes, because drain time is set by the worst partition, which is why per-partition lag matters.
