Reuse `AllocationGuard.bytesPerCall` and `BUDGET`, and throw an `AssertionError` (what a JUnit assertion throws) with a message written for a stranger:

```java
// A budget check with a failure message that says what to do.
public class ExportBudgetCheck {
    public static void main(String[] args) {
        boolean useConcat = args.length > 0 && args[0].equals("concat");
        long bytes = AllocationGuard.bytesPerCall(useConcat
            ? () -> CsvExport.toCsvConcat(CsvExport.ORDERS)
            : () -> CsvExport.toCsv(CsvExport.ORDERS));
        if (bytes > AllocationGuard.BUDGET) {
            throw new AssertionError(String.format(
                "CsvExport allocates %,d bytes per export of 500 orders; budget is %,d (%.1fx over). "
                + "Look for string concatenation or String.format in the loop. If the increase is "
                + "intended, raise BUDGET in AllocationGuard with a reason in the commit message.",
                bytes, AllocationGuard.BUDGET, (double) bytes / AllocationGuard.BUDGET));
        }
        System.out.printf("OK: %,d bytes per export (budget %,d)%n", bytes, AllocationGuard.BUDGET);
    }
}
```

```
$ java -cp out ExportBudgetCheck
OK: 35,824 bytes per export (budget 49,152)

$ java -cp out ExportBudgetCheck concat
Exception in thread "main" java.lang.AssertionError: CsvExport allocates 4,159,312 bytes per export of 500 orders; budget is 49,152 (84.6x over). Look for string concatenation or String.format in the loop. If the increase is intended, raise BUDGET in AllocationGuard with a reason in the commit message.
```

The message has the measured value, the budget, the ratio, a likely cause, and the honest way out. Compare with `expected true but was false`, which sends the reader into the code to rediscover all of that.

In a JUnit project the same check is a test method with `assertTrue(bytes <= BUDGET, () -> message)`. Keep the warm-up inside the test: measured cold, the count includes the interpreter's and the JIT's own behavior and changes from run to run.
