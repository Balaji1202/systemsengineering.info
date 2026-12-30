importance: 4

---

# Remove the lock order

Copy `Ledger.java` to another folder and change one line in `transfer` so the accounts are updated in the order the request names them:

```java
int[] ids = {from, to};                       // no fixed order
```

Reset the tables and run the safe test three times. What happens, and which line of the original protected you? How would you make the program survive this failure if a deadlock could still occur for some other reason?
