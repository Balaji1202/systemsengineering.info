1. **False precision.** 200,000,000 / 86,400 is about 2,300; "2,315" pretends to accuracy the inputs (10 million, 20) don't have.
2. **Average used as capacity.** Plan for a peak of 3 to 10 times the average: roughly **7,000 to 23,000 writes per second** at peak, not 2,315.
3. **Storage is per day, not per year.** 200 million × 1 KB = 200 GB **per day**, which is about **73 TB per year**.
4. **No replicas or indexes.** With indexes (×2) and 3 replicas, the yearly figure is closer to **400 TB**.
5. **Bits vs. bytes.** A 1 Gbit/s link carries 125 MB/s. 2,315 KB/s ≈ 2.3 MB/s fits, but the comparison mixed units, and at the real peak (and with fan-out to recipients, which multiplies reads) the margin shrinks.
6. **An anchor treated as a fact.** "One Postgres server can do 10,000 writes per second" depends on row size, indexes and hardware; it must be measured. Even if true, the peak above can exceed it.
7. **No redundancy.** "One server" has no spare for failure or maintenance. Capacity plans count the servers you need at peak with one (or one zone) down.
8. **No growth.** Nothing says how this changes when users double.

And the missing conclusion: at 73 TB a year and growing, retention and partitioning are the design questions, much more than the write rate.
