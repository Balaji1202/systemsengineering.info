importance: 3

---

# Read two class histograms

A service's memory grows for hours until it's restarted. You take two class histograms 10 minutes apart with `jcmd <pid> GC.class_histogram` (the top lines, numbers rounded):

```
first:
   1:   1,200,000   410,000,000  [B
   2:     600,000    19,200,000  java.lang.String
   3:     580,000    18,560,000  java.util.concurrent.ConcurrentHashMap$Node
   4:     580,000    27,840,000  com.example.session.SessionState
   5:      12,000     1,500,000  java.lang.Class

ten minutes later:
   1:   1,320,000   451,000,000  [B
   2:     660,000    21,120,000  java.lang.String
   3:     640,000    20,480,000  java.util.concurrent.ConcurrentHashMap$Node
   4:     640,000    30,720,000  com.example.session.SessionState
   5:      12,000     1,500,000  java.lang.Class
```

1. What is growing, and at what rate per minute?
2. What's your hypothesis about the structure that holds it?
3. Why might this not be a leak at all, and what would tell you which it is?
4. What do you do next?
