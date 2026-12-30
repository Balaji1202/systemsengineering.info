importance: 4

---

# Break replay

Change `orderWorkflow` in the tiny engine so it decides whether to apply a cooling-off period at random:

```java
if (Math.random() < 0.5) ctx.sleep(Duration.ofSeconds(2));
ctx.activity("create shipment", ...);
```

Run it a few times. What goes wrong on replay, and how would you write this decision so that replay is safe?
