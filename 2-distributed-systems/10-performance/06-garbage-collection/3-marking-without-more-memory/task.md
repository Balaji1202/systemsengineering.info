importance: 3

---

# Less marking without more memory

In the article, G1 with a 400 MB live set and a 1 GB heap spent about 17% of its CPU marking the old generation over and over. Doubling the heap fixed it, but suppose the container can't get bigger.

G1 starts a marking cycle when old-generation occupancy passes a threshold. By default it adjusts that threshold itself (adaptive IHOP). You can switch that off and set it yourself:

```
-XX:-G1UseAdaptiveIHOP -XX:InitiatingHeapOccupancyPercent=80
```

1. Predict the effect on marking cycles, GC CPU, and throughput.
2. If you can, run it the way the article did and compare.
3. What risk are you taking with a high threshold, and how would you notice it going wrong?
